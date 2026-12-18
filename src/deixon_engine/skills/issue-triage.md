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
   (**checked**); deixon reads code and models and never runs the user's code (**checked**:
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
6. **Preview.** If the person then wants an issue, hand the verification to the report-issue
   flow (**no check**); `verify_external_finding` never posts or files an issue, but a `bundle`
   run may record a local confirmation under the tree (**no check**: it has no filing path).

The order is the safety: collect → map → verify → separate provenance → preview. Filing an
external claim as if deixon confirmed it is not a shortcut, it is a provenance leak.
