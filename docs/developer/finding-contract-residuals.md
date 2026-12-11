# §9 residuals — the 0.7.0 finding contract

This landing implements the contract's records, functions, matrix, validator, store,
comparison, report and §9's four closed gaps. It does **not** carry all of §8's
before-the-first-commit list. The design (`designs/0.7.0-finding-contract.md`, pin
`41dc09a9…`, revision 6) is the specification and is not amended by this build; the items
below are admitted here, in the reviewer's words, so that a later landing inherits them as
tasks rather than a reader discovering them.

The reviews that named them are `reviews/finding-contract-build.55988ff0000.reviewer.md`
(advisories **A1–A9**) and `reviews/finding-contract-build.d7b34e3e0000.reviewer.md`, whose
blocking findings are F1 and F2 and which carries **A6** forward as an advisory.

## §8's before-the-first-commit list — not carried at this commit

- The records "as a JSON schema and as code that agree … (the schema is checked against the
  validator by a test)" — there is no schema file and no such test.
- The sealed pre-run section itself — the seven numbers, the populations, the denominators and the
  pass lines, dated and committed before the first replay — is absent. What exists is
  `probe-budget.yaml`: §9 item 4's recording of the probe budget, which the tools now read at the call
  (`contract.sealed_probe_budget`) and refuse without. It is not that section.
- The replay harness's "re-render a stored round's raw findings under the contract shape" — a
  stub (`run.Raw` + `first_sighting`, which is the *migration* half).

### The three items this commit carries, and the one it carries only in part

- **`record_disposition`** (absent before; §8 placed it in the before-list because "the log is") is
  `src/deixon_engine/mcp/server.py`; `DispositionLog.append` now has a caller outside tests. It refuses a
  fingerprint the store does not hold, which is one rule §2.5 does not state: the log's key is the finding's
  identity, and a line naming no entry is a ruling no report can read.
- **`report_finding`'s parameters** now carry the contract's fields (§2.1) and `title` no longer enters the
  record (§2.6, §2.8): the record is minted by `contract.mint_record`, checked by `contract.validate`, and
  written through `store.Store.write`, so a finding reported through the tool carries the contract's identity.
  The 0.6.0 record is still written when no contract field is passed, and that record is **not** the
  contract's: the two shapes coexist until the 0.6.0 log is retired, which is the compatible shape and not a
  second contract.
- **`review_diff`** carries the report: `findings` is §2.7's block over the contract's store, refused when a
  round record exists without its handed-in count or when an equation does not close. The round it renders is
  recorded with that count when no record holds it, because it is the next round's E2 denominator.
- **What is still unwired:** `report_finding` does not run the drop probe, so a `sites` locator is resolved
  and its span digest recomputed against the unit's source, but `probes` is the caller's number checked
  against the sealed budget rather than a count the tool took. The producer that mints it is the
  confirmation path, which is not on this surface.


### §8's "one planted fault per row of section 5" — met in five rows, not in two (A3, A8)

§8 makes the row list a before-commit item: every identity row plants a **second** as well as a
**missing** term. Two rows still plant nothing, and §8's own sentence is why they are named here.

- **A3.** `test_block_counts_sum_to_the_rows` plants E1, E1b, E2 and E4 and plants no E3 and no
  E3b, while §5's row for that test assigns both to it. The two plants live in
  `test_a_predecessor_has_exactly_one_successor` instead, so reverting E3b leaves the
  equation-summing test green. Fix: move the two plants, or name the test that holds them where
  §5 names this one.
- **A8.** §5's eighth-case row states the **smaller** case's figures — one finding, two
  predecessors, the row printing the predecessor it was not linked to, `E1(1,1) E1b(1,1)
  E2(2,2) E3(1,1) E3b(0,0)` — and no fixture in the tree plants them. Those figures close only
  where the second predecessor belongs to a suppressed finding; no test plants that rendering.
  Fix: plant it with the suppressed finding named, or drop the figures.

Both are open at this commit, and the doc had treated the test item as met.

## A2 — rule 4's declared link has a refusal and no store

`store.py`'s rule 4 is the **refusal** half only: a declared link is checked for redundancy and
for a double, then used for this round and forgotten. "In the store" is §2.5's own phrase for
rule 4, and there is no store — so a declared link must be re-supplied every round and is
invisible to the next round's comparison, which makes one of §8's "four link rules" half a rule.
Fix: a third append-only file beside the entries and the disposition log, read by `compare`.

## A6 — an unknown language raises `LookupError` instead of refusing

A code record whose path names no §6 language row — a `.rb`, `.rs` or `.kt` unit — reaches
`matrix_cell` with `language="unknown"` and raises
`LookupError: matrix is not a function: 0 rows for (2, code, confirmed, catalogue, unknown)` out
of `validate` and out of `Run.produce_round`. §2.2's "what a tool refuses" makes the validator's
outcome a `Refusal`, and its "refusal that must not become silence" makes a refusal **printed and
counted**; an exception out of the matrix is a crash doing a refusal's job, and out of the
producer it drops the whole round — the failure mode the refusal discipline exists to prevent.

Its reach in this tree is narrow: the only producer that mints records is `Run.first_sighting`,
which mints `schema: 1.0` / `basis: read` records and never reaches this tuple, and the MCP
surface that would let a person file a `.rb` finding did not exist when this was written (A1). It is
reachable today only by a caller handing `validate` or `produce_round` a code record over a path outside
§6's seven rows. It is nonetheless a **typed-refusal defect** and not a deferral: the fix is one
line — a cell for the unknown language, or an explicit `unknown-language` refusal.

**Since then the surface exists, and it refuses.** `report_finding` is reachable with a `.rb` unit, so the
`LookupError` is now a path a person can take. The tool closes it at its own boundary — `LookupError` out of
`validate` becomes a `FindingContractRefused` naming the missing §6 row, tested by
`test_a_language_with_no_matrix_row_is_refused_not_crashed` — and the defect inside `validate` is unchanged:
a caller that reaches `validate` directly still gets the exception, which is where the one-line fix belongs.

## A7 — §2.8's renderer path is not this module's

§2.8 proposes `src/deixon_engine/review/report.py` as §2.7's renderer; this build renders from
`findings/report.py`. The substitution is disclosed in the commit message and the previous review
judged it **acceptable** — `review/report.py` is the review-report gate, a different renderer, and
§2.8 marks every path it proposes as proposed. What remains is a sentence rather than a mechanism:
"with §2.8's paths" is then true of four modules and not five, and §8's "what calls it" list is a
list of six paths of which one moved.

## B5 — the harness's comparison: whose change was outstanding, and what is settled here

The reviewer settled the `weakened` question: **the harness is the wrong side, not the
contract.** Moving `direction` into `shape` would collapse two directions into one identity and
make clause 8 refuse the two-direction run the page mandates. The harness's error is larger than
`weakened`: the old harness reported a correctly linked rule-3 move as `lost` +
`disposition-violation` + `new` — three false classes on every relink.

**Half of that obligation was this build's, and it is the half settled here.** The wire shapes
disagreed: this export wrote round **labels** in `sightings` and the sighting records beside them
under `sighting_records`, while the harness reads a sighting out of `sightings` and nothing else.
The harness's **documented reading set is the interface** (`tools/findings_golden.py`: it reads
`fingerprint`, `mode`, `kind`, `unit`, `direction` and `sightings`, and each sighting's `round`,
`rule` and `predecessor`), so the export conforms to it: `Entry.export()` writes the sighting
dicts where that reader looks — `rule` and `predecessor` included — and carries the labels beside
them as `sighting_rounds`. The two golden rows assert the harness's own `compare()` and nothing
else, so a disagreement between the two sides is red rather than invisible.

**What remains is on the evals side, and it has been made there**: `work/finding-goldens`
(`2767b7da`) reads the link off `sightings` and reports a linked flip as `weakened` instead of the
three false classes. That branch is **unmerged**, and `deixon-evals`' `main` carries **no**
`tools/findings_golden.py` at all — both harness revisions exist only on `work/finding-goldens`,
forked at `31516278`. So these tests are measured against a sibling branch's working tree that this
repository cannot pin: **with that branch present `85 passed, 0 skipped`; with it dropped `81
passed, 4 skipped`**, the four rows naming themselves as skips. A green row that cannot tell the two harness revisions apart is not a bridge to the
interface, and a row that skips is the honest shape for a dependency this repository does not own.
