# Report an issue with the tool

*Use when the agent hits a tool bug, or the person wants to report one —
a bug in deixon itself. A finding in code outside deixon is not this
skill; verify it with `issue-triage` and follow that skill's report
steps instead. Nothing leaves the machine until the person has reviewed
the bundle and approved the upload, each in their own words.*

0. Collect first, with `collect_issue_bundle(root, tool, error, spec_paths, extra_files, args, note, impact)`.
   Name the failing tool, paste the error, attach the specs and logs. `impact`
   is the structured reported-impact record (consequence, triggers, reachability,
   counter-case, not-established); omitted, the honest not-established form is
   recorded and a vague "may cause issues" consequence is refused at filing
   (**checked**: `validate_bundle_impact` and the filing gate). The bundle
   lives under `<root>/.deixon/issues/`; `raw/` inside it is local-only and
   never ships (**checked**: the upload zip excludes `raw/`).
1. Minimize to an isolated repro and add it to the bundle's `raw/`. For a TLA+
   or Alloy issue the repro is a fresh minimal spec that fails on its own —
   never the user's slice, never with `@code` tags pointing at their tree.
   The repro MUST live under the bundle and carry no `@code`/`@at` tags
   (**checked**: `verify_issue_repro` refuses specs outside the bundle or
   carrying tree tags). When no isolated repro exists (a crash elsewhere,
   a UI-shaped complaint), say so plainly instead of shipping project code;
   the bundle records `entry: none` with the reason.
2. Redact with `redact_issue_bundle(bundle, rename_map, allowlist)`. The engine
   renames every project token (project, organization, package, file, variable
   and function names) to neutral names and reports leaks plus unmapped
   identifiers. Anything it flags, you map or the person allowlists with a
   reason — there is no third option. Re-run until the scan is clean (**checked**:
   filing refuses an unclean scan).
3. Prove fidelity with `verify_issue_repro(bundle, entry, raw_spec, redacted_spec, raw_cfg, redacted_cfg, reason, timeout)`.
   The redacted repro must fail exactly like the raw one; a mismatch means the
   redaction changed the issue, and filing stays refused until it matches.
   `entry` none is honest only with the reason (**checked**: the match, reason,
   and verify-required gates — filing without any verification is refused).
4. Review with the person: call `review_issue_bundle(bundle)`, show them the
   sheet — files, rename map, scan result, repro signatures — and let them
   read and edit the bundle itself. Then call
   `review_issue_bundle(bundle, decision)` with their own word. You MUST NOT
   decide for them. Any bundle change after approval voids it. **No check.**
5. File only with `file_issue(bundle, title, body_extra, repo, decision)`.
   First omit `decision` and show them the preview: title, body, zip contents,
   and whether `gh` is available. Then pass `decision="file"`: filings MUST come from
   the person's own yes, and the tool asks them, quoting title and repo (**checked**:
   filing without their elicitation record is refused). Without `gh` or auth the tool
   returns paste-ready text and the zip path instead — show both, do not improvise
   another upload.
6. Report the outcome: the issue URL when filed, or what the person must do
   by hand (paste where, attach what). Never claim an issue was filed when
   the tool returned `filed: false`. **No check.**

The order is the safety: collect → minimize → redact → verify → review →
preview → file. Skipping review or filing without the person's explicit
upload approval is not a shortcut, it is a leak.
