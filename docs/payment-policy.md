# Policy-aware recovery and compensation

Payment policy is opt-in, immutable and must be configured before the first
committed action. A policy-enabled database accepts only explicit simulated
transfer payloads containing source, destination, currency and positive integer
minor units. Account balances start from the trusted configuration. A direct
current approval fact named approval:<destination> must contain boolean true
and VALID status. The transaction checks liquidity, amount limit, currency,
unresolved obligations, and the existing revision-bound decision certificate.

Each transfer records two opposite native ledger postings in the same transaction
as its simulated action and history event. Revoking supporting evidence or direct
counterparty approval latches an OPEN remediation for every affected committed
transfer. Obligations survive later decision repairs. Recovery application
requires that OPEN obligations be compensated or escalated. Compensation
reverses the simulated ledger postings only if the trusted destination policy
permits it and sufficient funds remain. Escalation records MANUAL_REVIEW and
keeps new payments frozen; this version deliberately has no automated manual
review release. Duplicate compensation is idempotent.

The generic finite justification solver and standalone graph proof still verify
graph semantics, not external financial correctness. Payment gates are enforced
transactionally and independently replayed in native history, rather than
jointly optimized inside the finite graph cost objective. There is no real money
movement or external callback. No automatic inverse is claimed for irreversible
effects. Existing PR #6 histories with no payment records retain their state
digest semantics by omitting empty extension projections.

```sh
python -m retract.payment_demo --db payments.rl
python -m retract.history --db payments.rl verify
```

This is a single-currency, local synthetic model, not a banking system or
production financial compliance implementation.

Legacy GraphStore mutations on policy-enabled databases are rejected. Duplicate
commit and remediation responses check journal integrity before returning.
