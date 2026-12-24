# Bot teams: a driver bot decides, dev bots build

*Use when a bot provides requirements and another bot (or team) implements —
a driver bot plus dev bots under a framework loop. The dev bots are untrusted
for driver inputs: every driver input arrives in a signed envelope the engine
verifies, never as a tool parameter from the agent.*

0. Host the MCP server in the orchestrator, not in a dev bot. Set
   `DEIXON_DRIVER_PUBKEY` (`key_id:hex`) in the server's environment, out
   of every dev bot's control, and keep the private key host-side with the
   driver. That pins the key: every gate then counts only stored decisions
   a signed envelope backs, ignores `answers.yaml`, and elicits nothing. A
   key at `.deixon/driver.pub` or an agent-spawned server gives
   tamper-evidence only (key ids in every record), never proof.
   **Checked** when pinned (the server ignores unbacked records).
1. Make keys with the driver CLI, host-side:
   `python -m deixon_engine.driver keygen`, then `sign` each round's
   payload and `verify` before writing `driver.json` into the root's state
   folder. The public half may live at `.deixon/driver.pub` instead of
   the environment. The private key MUST NOT enter the workspace. **No check.**
2. Dev bots work headless and MUST NOT answer for the driver. When a tool
   returns open questions instead of asking, the framework — never the dev
   bot — reads `open_questions(root)` and `driver_envelope_info(root)` and
   presents the questions to the driver. A non-empty `unbacked` list from
   `driver_envelope_info` means something wrote `.deixon/` outside the
   driver's channel: report it to the driver, do not clear it. A `note`
   under its `deployment` block means the driver's deployment answers reach
   no stored model: report that too. **No check.**
3. The framework signs the driver's answers (free text by question id,
   typed answers, deployment, evidence, sharing, the judge choice, scenario
   digests, golden acceptances, issue approvals, filing text) into
   `driver.json`; the dev bot retries the same tool and the engine verifies
   the signature before reading a word. A present-but-bad envelope refuses
   everything that would consult it. The dev bot MUST NOT write, edit, or
   re-sign `driver.json`. **No check.**
4. Decisions take `decision` driver: `golden_review(repo, pkg, store,
   properties, alloy_properties, decision, ref)` applies the envelope's
   golden acceptances; `review_issue_bundle(bundle, decision)` its issue
   approvals; `file_issue(bundle, title, body_extra, repo, decision)` files
   with its repo, title and body. A relayed accept, approve or file is
   refused while the envelope covers it. You MUST NOT decide for the driver.
   **No check.**
5. Re-sign every round: the envelope carries only what the driver has said
   so far, and a stale envelope answers stale questions. Raise
   `payload.driver.round` (an integer from 1) each round you sign; once a
   round has been read, an older round, the same round over a different
   payload, or an envelope without a round is refused as a replay, while
   the same envelope re-read is fine. `driver_envelope_info` shows the
   round and, under `decisions`, how this run's decisions arrived by
   channel. When the driver and the answers file disagree on one answer,
   both refuse until one changes — neither voice silently wins.
   **Checked** (the round; the rest has no check).
