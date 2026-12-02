# Causal recovery slice (M2–M4)

Run after installing the project: python -m retract.challenge --db challenge.rl
(use a fresh path). The challenge uses native graph relationships for the
dependency snapshot, then runs deterministic reasoning and exact finite search.

* A dependency is a pinned evidence ID or decision:<logical key>. Current
  decision groups are explicit AND/OR groups. Superseded fact versions are
  invalid as current supports. A decision reference intentionally tracks its
  current validity rather than a pinned output version.
* Topological traversal rejects cycles. Incremental evaluation recomputes only
  the affected closure but currently loads and sorts the whole graph; no claim
  of sublinear total latency is made.
* Certificates are local SHA-256 integrity records, not signed authorizations.
  A global revision check conservatively rejects unrelated changes too.
  Validation and simulated action records commit in one native transaction.
  The local action ID is idempotent; there are no external financial effects.
* Recovery replaces declared justification groups, preserves previously valid
  decisions, and restores specified targets. Costs and alternatives are
  caller-declared. The solver enumerates a finite Cartesian product and labels
  truncated results FEASIBLE/UNKNOWN rather than claiming optimality.
* The independent verifier uses a separate recursive evaluator and checks
  every cheaper combination for an OPTIMAL claim, subject to a verification
  cap. It does not establish that the candidate catalog is complete in reality.
* Applying a plan checks its snapshot fingerprint and expected revision,
  archives old justification edges and persists a repair record.
* This is a single-workflow sandbox. Independent portable capsule verification,
  pinned decision outputs, policies, expiry, compensation, full replay,
  benchmarking and UI remain outstanding. Native runtime acceptance requires
  real Relate CI; do not interpret source code as a passing integration test.
