# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Sharing interfaces between repositories

*Level L3 · Audience: teams with two or more repos composing through interfaces · Time: 20 min · Prereqs: [what-deixon-stores.md](what-deixon-stores.md) · Next: [use-cases.md](use-cases.md)*

Two repositories on one machine (or one shared drive) compose through a registry: a
folder outside any repository holding versioned interfaces, golden histories, pins and
approvals. There is no server, no accounts and no network here; a hosted service would
implement the same contract with a different backend.

## Setup

Create the registry once, then point each tree at it. Either works; the file wins when
both are set, so the choice is committed with the repo:

```yaml
# <tree>/.deixon/policy.yaml
registry: /shared/deixon-registry   # absolute, or relative to the tree
```

```bash
export DEIXON_REGISTRY=/shared/deixon-registry
```

Use local filesystems (APFS, ext4, tmpfs). Opening a registry probes its lock; mounts
whose advisory locks do not work are refused rather than corrupted. Do not share a
registry over a mount that silently grants non-excluding locks.

## The flow, with two repos

`payments/` publishes; `orders/` binds, checks, and stays pinned until it re-binds:

1. Publish in the provider tree. This writes the tree copy as always, plus an
   immutable version (`interfaces/<bundle>/<digest>/`) in the registry. It leaves
   `LATEST` alone (except the first publish, which sets it) and lists the dependants
   pinned to something else: the re-check list.
2. Bind in the client tree. The pin (client, version) is appended to the registry;
   checks there resolve the pinned version, and verdicts name it
   (`published (reg:interfaces/<bundle>@<digest>)`).
3. Promote when the re-checks pass. `recheck_plan` lists the checks to run in a client
   tree against the candidate; `promote_interface` runs them for the trees it is given
   and refuses while any fails or is unknown unwaived. A waiver covers one provider
   version in one tree and needs the person's yes. Dependants with no tree given are
   reported unverified, never silently passed. Pins never move on promotion.

Golden approvals work the same way: with a registry, each approval is snapshotted
(`golden/<store>/<n>.json`, plus the decision state behind it and an `approvals.jsonl`
line) and runs read `LATEST`. Without one, the single file stays, with per-approval
history beside it.

## Who decided, and signatures

Registry pins and approvals record who decided: the driver key's identity when one is
configured, else git `user.email` labelled unverified. Approvals can additionally be
signed (`sign` on approval, `DEIXON_DRIVER_KEY` naming the key file); verification
checks each signed line against caller-supplied public keys and reports
verified, tampered, unsigned or unknown-key per line.
