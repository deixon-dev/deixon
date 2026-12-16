# Third-party software and hosted use

This page is an informational summary of what deixon bundles, what it only fetches, and what to re-check before
offering deixon as a hosted service. It is not legal advice.

## deixon's own licence

deixon is licensed under the Apache License 2.0 ([`LICENSE`](../../LICENSE)). That licence includes an express patent
licence from each contributor to users. [`NOTICE`](../../NOTICE) lists the third-party software bundled in the
distribution and the tools that are fetched rather than bundled.

## Python dependencies

[`pyproject.toml`](../../pyproject.toml) declares these runtime dependencies: `mcp`, `pydantic`, `pyyaml`,
`cryptography`, and an exact pin of `tree-sitter` with its JavaScript, TypeScript, Java and Go grammars. The optional
`judge` extra adds `litellm` and is used only for the API judge backend; the default install does not include it.
These packages are published under permissive licences. Their licence texts are not vendored here, so read each
package's own licence in its installed metadata.

## Bundled Java extractor jar

`src/deixon_engine/tools/dx-java-extract.jar` is built from [`extractors/java`](../../extractors/java) and shades
several libraries, all listed in `NOTICE`:

- JavaParser (dual-licensed LGPL 3.0 / Apache 2.0) and Javassist (MPL 1.1 / LGPL 2.1 / Apache 2.0) are used under
  the Apache License 2.0.
- Guava (with failureaccess and listenablefuture), JSpecify, Error Prone annotations and J2ObjC annotations are
  Apache License 2.0.
- Checker Framework qualifiers (checker-qual) is MIT; its licence text is inside the jar as `META-INF/LICENSE.txt`.

## External reasoning tools are not distributed

deixon does not ship TLA+/TLC, Apalache (and its solver z3), Alloy, the JDK, Lean or the Go toolchain. Each is
either already installed on the machine, or — for the jars that deixon fetches itself on first use
(`src/deixon_engine/tools/jars.yaml`) — downloaded from its upstream release and checked against a pinned SHA-256
hash. The JDK, z3, Lean and the Go toolchain are only looked for on the machine; deixon does not download them. Each
tool stays under its own upstream licence. Anyone who redistributes or hosts these tools is responsible for
complying with that licence.

## Fresh-reader command-line tools

When the person names a reader command (for example `claude -p`, `codex exec` or `gemini -p`) through
`DEIXON_JUDGE_COMMAND`, deixon starts that command locally, under the person's own installation and account.
`run_fresh_readers` in `src/deixon_engine/refine/readings.py` drives the readers, and the command is launched by
`src/deixon_engine/judge/__init__.py`. The providers' own terms govern that use. deixon neither bundles nor resells
those services.

## Before offering a hosted service

A factual checklist to re-check first:

1. Redistribution and network-use terms of any upstream solver, JDK, Lean or Go toolchain you would bundle or expose to other users.
2. Each provider's terms of service for programmatic or hosted invocation, and for reuse of its output.
3. Product names in documentation are used only to identify those products, with no implied sponsorship or
   endorsement (see the trademark paragraph in `NOTICE`).

If any answer is unclear, ask the relevant upstream project or provider, or a lawyer. This page does not settle it.
