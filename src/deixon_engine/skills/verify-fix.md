# Skill: verify-fix

*Use when a fix for a deixon finding has landed (or is proposed) and the person wants
deixon to re-check the fixed tree before the finding is called resolved.*

## Flow

0. **Collect the original.** Call `verify_fix` with the fixed `root` and one check target —
   `spec` + `cfg` for TLA+ or `model` for Alloy — and the original trace through
   `confirmation_id` (the local log id `confirm_counterexample` recorded) (**checked**:
   `verify_fix` refuses a missing tree or target, and a half-pair `spec` without `cfg`).
1. **State the fix state.** Pass `merged` and `on_main` as the person states them; deixon
   cannot verify a merge, it only re-checks the tree it is given (**checked**: `verify_fix`
   computes `resolution` as merged AND on_main AND fixed-confirmed, never from a caller's wish).
2. **Detect a shape change.** Pass `original_spec_text` and `original_cfg_text` when the
   original bytes are known; a changed spec reports `model-changed`, a changed cfg reports
   `uncertain`, and neither re-runs the old trace against the new model (**checked**: `verify_fix`).
3. **Re-check.** Run `verify_fix(root, spec=..., cfg=..., confirmation_id=..., merged=..., on_main=...)`;
   deixon reads code and models and does not run the user's code to reach a verdict (**checked**: the provenance
   record carries `runtime_executed: false`).
4. **Report the verdict.** Show `fixed-confirmed` (the original trace no longer reproduces — not a
   proof the fix is correct), `still-present`, `model-changed`, or `uncertain` with the provenance
   note (**checked**: `render_fix` prints the verdict, resolution and note).
5. **Keep the two provenances apart.** Show an external claim as `external-unverified` beside
   deixon's re-check, never as deixon's evidence (**checked**: `verify_fix` keeps the external
   record separate and never upgrades it).
6. **Report the record.** Show that the result was appended to the local verify-fix log and that
   nothing was posted or filed (**checked**: the tool appends a local line only).

The order is the safety: collect → state the fix honestly → detect a shape change → re-check →
separate provenance → read the record. Marking a fix resolved without the re-check on the merged
main is not a shortcut, it is a false resolution.
