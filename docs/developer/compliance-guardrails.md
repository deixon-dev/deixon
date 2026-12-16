# Compliance guardrails

A practical checklist for anyone (human or agent) changing code, packaging, docs or any other
produced material in this repository. The aim is simple: nothing here should accidentally publish
someone else's work, claim someone else's endorsement, or state a fact we cannot support.

This page is guidance for contributors, not legal advice. When a case is not covered here, stop and
ask the owner before committing.

## Original work and sources

- Write original code and prose. Do not copy text, code or data from third-party projects, docs,
  blogs or generated output. A regression test uses a small constructed fixture with our own names
  that reproduces the shape instead of copied material.
- When a fact comes from an outside source, cite it in the same place: the source URL and the date
  it was read (for example a comment, a doc footnote, or the claim row it supports).
- Paraphrase in our own words; a quote is short, attributed, and rare.
- Third-party names are used only to identify those tools and formats (nominative use). Nothing
  here implies affiliation with, endorsement by, or derivation from those projects.

## Dependencies and licences

- Before adding or upgrading a Python dependency, check its licence. Use permissive licences only
  (Apache-2.0, MIT, BSD, ISC and similar). Do not add a copyleft dependency (GPL or AGPL family).
- Record every dependency in `pyproject.toml`, pinned where the tree pins. If a dependency is
  optional, keep it optional: it belongs under `[project.optional-dependencies]`, never in the
  default install.
- The project's own licence is Apache-2.0 (`LICENSE`). `NOTICE` carries the third-party notices
  that must ship with it.

## Bundled binaries and jars

- Any binary tracked in the tree — in particular a jar under `src/deixon_engine/tools/` — must be
  named in `NOTICE` together with the third-party components shaded into it and their licences.
  Adding a jar without a `NOTICE` entry fails `tests/test_compliance_guardrails.py`.
- Where a library is dual-licensed, `NOTICE` states the licence chosen for this use. The bundled
  Java extractor jar uses JavaParser and Javassist under Apache-2.0, and `NOTICE` says so.
- Rebuilding a bundled jar means re-checking its contents against `NOTICE`: every shaded library
  in the jar must be listed there.

## External tools are fetched, never vendored

- TLC, Apalache (and its solver z3), Alloy, the JDK and Lean are never vendored into this tree.
- They are downloaded on first use as a pinned upstream release, verified against the SHA-256
  hashes in `src/deixon_engine/tools/jars.yaml`, or the installed system tool is used instead.
- To change a version: download the new upstream asset, record its URL, version, licence and
  SHA-256 in `jars.yaml`, and re-run the checks that depend on the tool's version.

## Fresh-reader and judge CLIs

- The fresh-reader CLIs (`DEIXON_JUDGE_COMMAND`, and commands such as `claude -p`, `codex exec` or
  `gemini -p`) run locally under the person's own account. They are never bundled, proxied,
  resold, or offered as a hosted service by this project.
- Use each provider under its own terms. Do not commit credentials, and do not record output that
  a provider's terms treat as private to the account holder.

## Public wording

- State facts, with citations. Prefer plain sentences; gloss jargon with a short example the first
  time it appears (for example: a "slice" is one small part of a codebase modelled on its own,
  such as one file and the functions that share its state).
- Name third-party tools nominatively only, as above. Do not state funding or valuation amounts,
  and do not use hype or judgemental labels: superlatives, words that praise rather than describe,
  or ranking language ("the leading", "the obvious choice") belong in neither docs nor release
  notes. The banned list itself lives in `tests/test_compliance_guardrails.py`.
- Every public claim stays within the grade its row allows in `docs/claims.md` (the claim
  ladder). If proving a stronger wording is not in hand, use the weaker wording the ladder permits.

## Personal data and secrets

- No machine paths, home-directory paths, private email addresses, or private records anywhere in
  the tree. Instructions use placeholders such as `/path/to/...` and `example.com`.
- No secrets or keys: tokens, private keys, credentials, `.env` files. A leak check runs on every
  commit and in CI and refuses machine paths and private email addresses; it cannot recognise
  every secret, so the rule binds as written.
- Names of people appear only where attribution belongs, such as licence and notice files.

## Checks to run when you touch these areas

```sh
PYTHONPATH=src:shims/python python3 -B -m pytest -q -n0 -p no:cacheprovider \
  tests/test_compliance_guardrails.py tests/test_packaging.py \
  tests/test_public_wording.py tests/test_repo_links.py tests/test_rules.py
```

Say what would make each new check fail before trusting it, and show it failing once on a planted
violation (the planted-fault tests in `tests/test_compliance_guardrails.py` do this).

Related: `docs/developer/third-party-and-hosted-use.md`, when present, sets out the factual basis
for third-party and hosted use; `NOTICE` and `LICENSE` are the texts that ship.
