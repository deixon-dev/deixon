# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Guide: a Node slice from proposal to TLC verdict (a message subscriber)

*Level L2 · Audience: from-code users past their first run · Time: 45 min · Prereqs: [getting-started.md](getting-started.md) · Next: [field-guide.md](field-guide.md)*

This walks one code-mode run on a small constructed Node.js tree, printed in full below so you can follow along.
Every command ran against that tree; outputs are quoted verbatim. Node support is new: read "What is not
there yet" before you rely on a result.

## 1. The tree

Any JS/TS tree works. deixon treats a tree as Node when it has a
`package.json` (a stray file of another language no longer hijacks it). No
Node toolchain is needed and nothing is installed, built, or run: the
engine reads JS/TS with its own in-process parser (tree-sitter grammars
pinned in `pyproject.toml`).

The run used this tree, a mailing-list subscriber that pumps messages off
an event emitter, reports a count on a timer, and can be stopped and reset
from the outside:

`package.json`:

```json
{"name": "mlist", "version": "0.1.0", "type": "commonjs"}
```

`queue/subscriber.js`:

```js
'use strict';

// A mailing-list subscriber: pumps messages off an event emitter, reports a
// per-minute count on a timer, and can be stopped and reset from the outside.
class Subscriber {
  constructor(client) {
    this.client = client;
    this.running = false;
    this.delivered = 0;
  }

  start() {
    this.client.connect();
    this.running = true;
    this.client.on('message', (msg) => { this.deliver(msg); });
    this.timer = setInterval(() => { this.report(); }, 60000);
  }

  stop() {
    if (!this.running) {
      return false;
    }
    this.running = false;
    clearInterval(this.timer);
    return true;
  }

  async deliver(msg) {
    const seen = this.delivered;
    await this.client.handle(msg);
    this.delivered = seen + 1;
  }

  report() {
    this.client.sendStats(this.delivered);
  }

  reset() {
    this.delivered = 0;
  }
}

module.exports = { Subscriber };
```

Save the two files under a scratch directory (proposing writes `.deixon/`
into whatever root you hand it) and run the steps below against it.

## 2. Propose slices

Call `propose_slices(root)`. On this tree it returns 1 scored-track
proposal and nothing on the other tracks: `sl-1e46437bb1` (score 3.73) on
`Subscriber.delivered`, written by `deliver` and `reset`, read by `report`:

> `Subscriber.delivered` is written by 2 functions and reached from several
> user callers, if one object is shared with no lock in common; no
> interpreter lock [...]; on one event loop another task can run at a
> suspension (await) inside the window [...].

The proposals are saved in `<root>/.deixon/slices/proposals.json`.

## 3. Screen and choose

`choose_slices` needs a screen verdict, with a reason, for every proposal in
scope — here the one. Read the code for it:

- **`delivered`:** a survivor. `deliver` reads the counter, awaits `handle`,
  then writes `seen + 1`, while `reset` zeroes it from outside: a reset in
  the await gap is overwritten and lost. Chosen.

## 4. Generate the skeleton

Call `generate_skeleton(root, "queue", slice="sl-1e46437bb1",
module="SubscriberDelivered", write=True)`. (The bundle is `queue` because
`subscriber.js` sits in that directory; a file at the root would put the
bundle at `(default)`.) It declares:

- the slice's state, `delivered`, with an `@code` tag;
- one `FALSE` placeholder per listed function (`Deliver`, `Report`,
  `Reset`).

Coverage is `covered`: the skeleton declares all 1 slice state item. The
spec lands in the bundle's spec directory — here
`<root>/queue/.deixon/SubscriberDelivered.tla`.

## 5. Refine (the agent's part)

The property is "once the reset and the delivery are both done, the counter
holds exactly the deliveries completed since the reset":

```tla
NoLostReset == (pc["d"] = "done" /\ pc["r"] = "done") => delivered = completedAfter
```

with `Read` (loads `seen` at the `const seen` line), `Write` (stores
`seen + 1` at the `this.delivered = seen + 1` line, counting the delivery
when the reset already ran), and `Reset` (zeroes the counter), each tagged
with the `@code` of its function and an `@at` line. `completedAfter` is a
ghost: deliveries completed after the reset.

## 6. Check

`tla_check` on the refined spec plus a three-line cfg (`SPECIFICATION Spec`,
`INVARIANT TypeOK`, `INVARIANT NoLostReset`) returns outcome `violated`,
quoting the defect trace:

```
1. start: resetDone = FALSE, seen = 0, completedAfter = 0, pc = [d |-> "read", r |-> "run"], delivered = 1
2. Read [code: queue.subscriber.Subscriber.deliver]: seen: 0 -> 1; pc: [d |-> "read", r |-> "run"] -> [d |-> "write", r |-> "run"]
3. Reset [code: queue.subscriber.Subscriber.reset]: resetDone: FALSE -> TRUE; pc: [d |-> "write", r |-> "run"] -> [d |-> "write", r |-> "done"]; delivered: 1 -> 0
4. Write [code: queue.subscriber.Subscriber.deliver]: completedAfter: 0 -> 1; pc: [d |-> "write", r |-> "done"] -> [d |-> "done", r |-> "done"]; delivered: 0 -> 2
```

The delivery reads 1, the reset zeroes, and the stale write lands 2: one
delivery since the reset, counted as 2. `confirm_counterexample` judges the
trace against the code statically and returns **confirmed**, evidence
"statically confirmed":

- **Contexts:** "step 0 (d Read) and step 1 (r Reset) both run on the main
  loop: it re-enters one through the other's awaits".
- **Locks:** "no lock held at both".

From here the normal flow resumes: `report_finding` files it, and the usage
question — is `reset()`-during-`deliver()` reachable from the subscriber's
callers? — goes to the person.

## What is not there yet

- The pairing needs a deferral edge: an event handler, a timer, or an I/O
  callback, with an `await` inside the window. Methods that only await,
  with no handler or timer in the tree, propose nothing.
- Confirmation checks branch conditions only in part: a guard-shaped model
  can confirm cleanly, so read the guards yourself.
- Neither the pattern nor the structural track fires on this tree, and
  the Alloy skeleton refuses the class (its fields are untyped, not
  containers or integers): structural depth here is own reading.
