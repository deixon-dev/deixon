# Agent guide for ledger-tools

`Ledger` is the only writer in this package. Read this file before changing the writer.

### Ledger(options)

- `root` must be provided, or `Ledger` throws when it is constructed.
- `retention` must be a whole number of days.

### Ledger.append(entry)

- `root` must be a provided option before `append` writes anything.

### Ledger.rotate(name)

- `archive` must be an absolute path before `rotate` copies the journal.
