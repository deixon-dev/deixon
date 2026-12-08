# Contributing to deixon

Thank you for your interest.

## What is welcome

- **Issues:** bug reports, false positives and false negatives, confusing reports, install problems. A minimal
  reproduction helps most: the code (or a small tree), the tool call, what you expected, what you got.
- **Discussions:** questions, use cases, ideas.

## What is not accepted yet

**Pull requests are not accepted at this time.** deixon is open source but not yet open to outside code
contributions. A PR will be closed with thanks, and its idea is welcome as an issue. This keeps authorship simple
while the project settles; when contributions open, this file will say how, including the contributor agreement
that will apply.

## How the project is developed

deixon is developed with AI assistance under the owner's direction and review: the owner decides what is built,
reviews each change, and keeps the dated decisions behind it. Every commit an AI agent helped write ends with
`Co-Authored-By: AI coding agent`.

## Public claims

Wording anywhere public (this README, the manual, developer docs, the blog, a release note) stays within the grade
its row in [docs/claims.md](docs/claims.md) allows: "can" and "accepts" for an experimental capability, "has found …
in [named example]" for a demonstrated one, a rate with an interval and its provenance for a measured one. A narrow
reach is stated in quantity — the detector kinds, the worked examples, the denominator and what is excluded — and a
limit the repository does not measure is written "not measured", never a softer adjective. `tests/test_claim_wording.py`
and `tests/test_public_wording.py` check the mechanical part.

## The name

You may fork and modify the code under the Apache License 2.0. The name is a trademark and is not part of that
licence: a modified version may not be published under the name "deixon", and saying a fork is "based on deixon" is
fine. [TRADEMARKS.md](TRADEMARKS.md) gives the details.
