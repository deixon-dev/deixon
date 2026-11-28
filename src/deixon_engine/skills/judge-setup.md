# Skill: setting up direct-model judge backends

Goal: take the person from "yes, deixon may call a model" to a verified working backend — or leave them
confidently on hand-back. A MUST here is a must-do.

## Steps

0. **Start from status, never from blank.** Call `judge_setup(root)` first: it reports the backends, the
   recorded choice, and the install and key guide. Quote its install command exactly (it names the Python
   running this server); never shorten it to `pip install` (**checked**: the probe fails without the extra).
1. **Say the trade before any key exists.** In your words: which vendor's API the code will go to, that it
   bills their account per token on top of their agent subscription, roughly what the default budget costs,
   and that air-gapped users stay on hand-back. Nothing proceeds without their yes (**no check**: a
   conversation cannot be mechanised — ask, and wait for the answer).
2. **Walk the key creation.** Per the guide: where to create the key, saved alone in a file only they can
   read, named by `DEIXON_JUDGE_KEY` in the server's settings; then restart the session so the server sees
   it. Never repeat key content: it never appears in any tool result (**checked**: no result, record, or
   status line carries it), so anything showing it did not come from deixon. Never ask to see the key
   either (**no check**).
3. **Enable and verify.** Call `judge_setup(root, action="enable")`: it verifies the key with one tiny probe
   call and records provider, model, token budget, and whether untested models may answer anyway (flagged).
   Then call `judge_setup(root, action="tryout")`: two tiny checks smoke-test the model (exact JSON format,
   trivial reasoning) and report pass or fail with advice. Read the report aloud: a pass is a smoke test, not
   a quality grade; a fail advises (command backend, another model, raise an under-sized budget) but changes
   nothing — the choice stands either way, and a failed tryout never unconfigures (**checked**).
   On `need_key`, go back to step 2; on `probe_failed`,
   read the reason (a bad key, an unknown model, no quota) and fix that, never retry blindly; if it names the
   missing extra, install with the exact command from step 0 and call enable again.
4. **Prove it before depending on it.** Run one narrow step both ways on the person's tree — engine-run
   readers against agent-run readings on the same document — and show agreement and token counts side by
   side. Only then treat the backend as the default path.

## Rules

- Never write, quote, or ask for key content. The file path is fine; what is inside it is not yours to see.
- Never re-run enable to clear a `probe_failed`: fix the named cause first.
- A `not_enabled` (declined, cancelled, unclear) decision stands: record nothing yourself, and offer hand-back.
