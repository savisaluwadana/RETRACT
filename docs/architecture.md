# Architecture and trust boundaries

## Execution model

One local database per client. A dedicated transaction worker owns the native
Relate connection. Revision checks, modeled-state integrity checks, graph
changes, simulated effects and journal writes share a transaction.

A Fact points through CURRENT to a FactVersion; replacements preserve prior
versions through SUPERSEDES. Decision nodes link through HAS_JUSTIFICATION to
one or more AND groups, and each group REQUIRES explicit fact versions or
logical decision references. Alternative groups are OR. Retired groups remain
in the graph. Unknown and invalid dependencies never authorize execution.

The graph is a DAG. Full evaluation uses topological order; selective
evaluation computes reverse closure but still scans dependencies/topological
order. The independent oracle walks dependencies with an iterative DFS.

The finite optimizer chooses exactly one declared replacement per target,
minimizes declared nonnegative costs, and preserves all previously valid
decisions. Budget exhaustion distinguishes feasible/unknown from exhaustive
optimal/infeasible. The verifier checks the model/catalog and independently
enumerates cheaper alternatives when certifying optimality.

## Mutation and assurance

The revision-bound action certificate carries a graph fingerprint, action ID,
decision and payload digest. The trusted catalog owns payloads. Commit
revalidates against current state and optionally enforces direct payment
approval, liquidity, transfer limits and unresolved remediation. A committed
simulated payment records paired postings. Corrections latch obligations;
compensation or escalation is explicit and preserved in history.

Every successful mutation records a hash-linked HistoryEvent with a modeled
state digest. Verification rebuilds a fresh native graph by executing commands
and comparing each event. Durable branches are reconstructed journal prefixes;
promotion supports one verified recovery from an unchanged parent head, not
arbitrary merges. Mission Control promotion checks the complete catalog.

## Trust boundaries

Models are untrusted proposal selectors. Provider outputs must contain one
known valid action ID; the local gateway still checks revision, decision and
payload. Native records and proofs are integrity evidence relative to the
declared inputs, not evidence that external facts are true. A trusted
independent head/manifest digest is needed to distinguish a wholly rewritten
but consistent history. Local actors with filesystem write access are trusted.

The browser server binds only to loopback, checks Host and command token,
uses a restrictive CSP, and serves no arbitrary path. It is not a multi-user
service. No network inference runs from the default browser challenge.

## Limitations and future work

Single process, one writable client per file, no distributed coordination.
No real payments, external effects, authenticated signatures, arbitrary
branch merges, generalized policy language, or joint financial cost
optimization. Full modeled state hashing and journal validation are expensive
on large graphs. Model adapters are optional; live-provider acceptance is
separate from mocked contract CI. Browser session state is ephemeral; native
files persist. The release bundle contains synthetic examples only.
