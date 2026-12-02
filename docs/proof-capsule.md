# Portable recovery evidence v1

A successful repair persists its before/after snapshots, finite candidate
catalog, selected plan, cost, status, revision and independently evaluated
decision states in a native Relate RecoveryRecord in the same transaction as
the graph mutation.

## Reproduce

```sh
python -m retract.challenge --db challenge.rl --proof recovery.json
python -m retract.proof recovery.json
python -m retract.proof recovery.json --db challenge.rl
```

The first verification is offline, without a database or AI dependency. The
second additionally matches the artifact against the committed record in the
native Relate file, opened read-only. Both return a nonzero exit status on
verification failure. The database and JSON together form the portable
challenge evidence. Preserve both after the database has closed.

Use --expected-digest with a separately trusted digest if a trusted party has
published one. A hash alone is not authentication: an attacker who replaces
the entire model, catalog and digest can fabricate a different internally
consistent history. The verifier neither proves the completeness of the
declared model nor authenticates external facts.

It checks model consistency, target validity, preservation of previously
valid decisions, cost, bounded exact optimality, the resulting graph and
before/after statuses. The native verification checks the persisted record;
it does not establish provenance of the entire database file.

This version deliberately excludes actual external effects, cryptographic
signatures, recovery of irreversible actions and distributed consistency.
The native integration test is required for release acceptance.
