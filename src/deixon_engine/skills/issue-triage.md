# Skill: issue-triage

*Use when an external finding arrives — another AI tool's claim, a pasted trace, or an
issue reference — and the person wants deixon to check it against the code before anyone
files it.*

## Flow

0. **Collect the claim.** Record the external finding's text, origin (`source`), optional
   `trace` and `issue`, and the target `root` (and `revision`) it points at (**checked**:
   `verify_external_finding` refuses an empty claim or a missing target).
1. **Map it to a check.** Name `spec` + `cfg` (TLA+) or `model` (Alloy) to check the claim
   against; `bundle` adds a static confirmation on a TLA+ finding (**checked**: a half-pair
   `spec` without `cfg` is refused by the tool).
2. **Verify.** Call `verify_external_finding(root, text, source=..., spec=..., cfg=...)`
   (**checked**); deixon reads code and models and does not run the user's code to reach a verdict (**checked**:
   the provenance record carries `runtime_executed: false`).
3. **Read the outcome.** `confirmed` means deixon independently statically confirmed the
   claim, `model-level` means a model counterexample with no code confirmation, and
   `uncertain` means deixon could not confirm or refute (**checked**: the external claim
   stays `external-unverified` in every outcome).
4. **Show the two provenances separately.** Print the external observation as `external
   provenance` and the deixon check as `deixon provenance` in two lines (**checked**:
   `render_verification`), and never present the external observation as deixon's evidence
   (**checked**).
5. **Reuse the blocks.** Show the Reproducer outline (not run by deixon) and the Reported
   impact block in the not-established form when no consequence is derivable (**checked**:
   `render_verification` emits both).
6. **Compose the report in this required order** when the person wants to file the finding
   with the affected project. `render_verification` already emits the paste-ready section
   with its two provenance paragraphs kept apart (**checked**: `render_verification`).

   - **Provenance & Disclosure first.** The report opens with who the reporter
     is (the person, in their own words — not a maintainer of the affected
     code path and not claiming runtime experience with it), the deixon engine
     version/commit behind the check, that deixon is static-only (it read the
     code and did not run it to reach a verdict), the evidence level for each claim
     (`statically confirmed`, `model-level`, `uncertain`, or
     `external-unverified`) with a one-line plain-language definition, any
     observation from another AI tool or a runtime run kept in its own
     paragraph and labelled `external-unverified`, and a plain "not run as a verdict" for the runtime behaviour.
   - **Reproducer outline.** Entry point, preconditions, the exact step
     sequence, inputs, and the expected observable — or an honest
     "no isolated repro" with the reason. Mark it "not run as a verdict"; a
     human or CI executes it to confirm runtime behaviour.
   - **Impact.** Consequence (a falsifiable end-state), trigger conditions
     with a plausibility ordinal (no invented rates), reachability and
     sharing assumptions, the counter-case, and an explicit NOT ESTABLISHED
     list.
   - **Own voice / no fix direction.** The person's own words for anything a
     maintainer will read; no agent-authored PR unless a maintainer asks;
     the fix direction and API contract are the maintainer's decision, not
     deixon's.
   - **Template compliance.** Read the target repo's issue template,
     contributing guide, and AI policy first and render the body to them;
     disclosure wording is finding-specific, not pasted boilerplate.

7. **Preview.** Show the person the composed report before they file it; the
   verification itself never posts or files an issue (**no check**:
   `verify_external_finding` has no filing path), and a `bundle` run may record a
   local confirmation under the tree (**no check**: it has no filing path).

The order is the safety: collect → map → verify → separate provenance → compose →
preview. Filing an external claim as if deixon confirmed it is not a shortcut, it is a
provenance leak.
