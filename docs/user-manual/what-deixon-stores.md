# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> What deixon stores

*Level L2 · Audience: users with a tree deixon has touched · Time: 10 min · Prereqs: none · Next: [sharing-between-repositories.md](sharing-between-repositories.md)*

Everything deixon writes lives in state folders: `.deixon/` beside the code it
describes (per module) and at the tree root (shared state). The complete inventory is the
`STATE_KINDS` table in the engine, and the `state_inventory` tool lists what is actually
present under a tree, with class, size and writer.

## The classes

| class | meaning | examples |
|---|---|---|
| `decision` | person-decided; reviews read it from the base | `answers.yaml`, `policy.yaml`, `deployment/`, `scenarios.jsonl` |
| `repo` | belongs with the code | specs, `slices/`, `workflow/`, `findings.jsonl`, `judge.jsonl` (recorded judge calls) |
| `contract` | shared across modules or teams | `interfaces/`, `greenfield_pins.json` |
| `cache` | rebuildable; safe to delete | `cache/` |

No secrets live under a state folder. The driver private key stays where it was made, and the judge API
key stays in its file outside any checkout: only the choice to use it is recorded, in `policy.yaml`.

## What you can delete, move, or commit

- Delete `cache/` any time; it is rebuilt on demand.
- Commit specs and interfaces with the code: a clone that brings the module brings its
  spec. Decision files (`answers.*`, `policy.yaml`) are also worth committing once the
  person has ruled: they record judgement, and reviews diff them.
- `root_id` identifies the tree to a registry. Do not commit it knowingly: two clones
  sharing one id read as one tree. If a clone shares one, delete the file; a fresh id
  is generated on next use.
- Golden stores keep per-approval history beside the file (`<store>.history/`),
  newest wins. The file itself stays the current snapshot.

## Shared across repositories

Contracts shared between repositories live in a registry folder outside any repo
(see [sharing-between-repositories.md](sharing-between-repositories.md)). With no
registry configured, everything behaves exactly as above.
