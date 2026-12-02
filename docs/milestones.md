# Milestone contract

M0: Native Relate installation, rollback, persistence/reopen and thread ownership.
M1: Versioned facts, revision checks, explicit justification graph, basic CLI.
M2: Transitive dependency DAG, cycle rejection, incremental correction, oracle.
M3: Decision certificates, guarded simulated action execution, idempotency.
M4: Exact finite recovery search, independent verifier, cost and invariant checks.
M5: Portable execution capsules, reproducible benchmark and interactive challenges.

M0/M1 are not accepted until native CI passes. M1 currently supports one graph
and decisions depending only on pinned fact versions. Decision versioning,
command idempotency, policy constraints and expiry are deferred to later gates.

## Design constraints

* Relate is authoritative; no substitute database or silent in-memory fallback.
* All mutations serialize with expected revision validation inside the transaction.
* Failed commands roll back all their writes.
* Explicit dependencies only; missing evidence fails closed.
* No real external financial effects.
* No claim of optimality outside an exhaustively verified finite search space.
* Independent verification and real benchmark results precede submission.

## Next acceptance gate

Compare incremental transitive invalidation to full topological recomputation
on generated DAGs; preserve independent justifications and reject cycles.
