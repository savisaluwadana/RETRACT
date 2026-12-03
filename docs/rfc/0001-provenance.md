# RFC 0001: Transport-independent execution provenance

Status: v1 contract baseline; scoped local implementation in PR #13. Later guard and MCP semantics are explicitly reserved.

## Boundary

The Python adapter and a future MCP adapter emit the same JSON envelopes:
schema_version (retract.provenance.v1), event_id, kind, payload. The native
engine assigns journal revision; a duplicate event ID fails closed. Scope
lifecycle and decisions are reconstructed from native journal events. A native
transaction binds graph mutations and normalized event/result together. No
runtime object, tool callable or ContextVar enters the core. The existing
Relate journal and recovery engine are retained; no parallel database.

Public SDK entry point: RetractClient.ingest_event(event, expected_revision=...).
A dict or strict serialized JSON is accepted; no adapter is required.

## Event payloads

ScopeOpened: scope_id, parent_scope_id (nullable).
ResourceObserved: observation_id, scope_id, resource_uri, version_token,
content_hash, trust_tier, query_signature, revalidation.
DecisionRecorded: decision_id, scope_id, action_intent, dependencies
(array of observation_id + guards array), output_hash.
ScopeClosed: scope_id, status (committed or aborted).
ResourceChanged: resource_uri, previous_fingerprint, version_token,
content_hash, trust_tier, query_signature, revalidation.
AuthorizationRequested: decision_id, revision_token, action_id, action_intent.
AuthorizationResolved is an engine-produced result within the request's journal
record (not a client-submitted event). The future external idempotency key is
reserved for PR #16; include action identity and intent digest in its derivation,
not only decision ID and revision, and require downstream API cooperation.

A single decision per scope, complete read-set required, no more reads after
decision recorded. A caught wrapper/tool failure poisons its scope. Scope close commits the native decision and its output
resource atomically; aborted/open scopes cannot authorize. A crash may leave an
open scope in the journal; it is never implicitly committed. Inherited
ContextVars cannot be used by another task; independently opened concurrent
scopes are isolated. A parent explicitly consumes a committed child via
decision://ID with child commit revision and output hash; native dependency
also checks child validity. PR #13 does not support replacing child outputs or
recovery-aware early cutoff; same output alone is insufficient when invalid.

## Canonicalization

Profile RETRACT-JSON-v1: sorted Unicode code-point object keys, compact JSON,
ASCII escapes for non-ASCII characters and DEL (U+007F) (lowercase hex, surrogate pairs for
astral code points), UTF-8 bytes, standard JSON escapes, no trailing newline.
Reject duplicate keys, unpaired surrogates, nonfinite values, floats, integers
outside +/- (2^53-1), non-string object keys, nesting beyond 64. Decimals must
be explicit strings. This is a restricted portable profile, NOT RFC 8785
(JCS). Golden vectors pin the encoding. Existing v0.1 recovery proof hashing
remains unchanged. Raw resources are not persisted by this adapter; only
identity, digest, recipe metadata and decision intent are recorded. Trusted
integrators must avoid secrets in recipes, URIs and intents.

## Guards, trust and corrections

Observations are immutable and do not contain guards. Dependency edges have
a reserved guards array; nonempty arrays are rejected until PR #14.
Guard version 1.0 will use deterministic declarative JSON paths and predicates,
with decimal-string baseline/tolerance and exact arithmetic; zero baseline
fails closed for relative tolerance. Query invariant includes baseline,
direction (gte/lte/eq), aggregate and field, query parameters. Missing values
or evaluation errors fail closed. No arbitrary Python lambdas.

Tier native: source-provided version plus content digest; a reused token with
different content is rejected. Tier snapshot: canonical digest as synthetic
token and explicit idempotent_read_only recipe; not authorizable until
trusted revalidation is implemented. Tier unverifiable: no version,
never authorizes in PR #13. All versions are assertions by trusted adapters,
not source authenticity. Query-marked reads fail closed pending PR #15.
No automatic reread in PR #13. PR #16 must use trusted tool registry, allowlist,
read-only capability, budgets and timeouts; a boolean alone is not proof of
safety. Corrections are explicit compare-and-set against identity fingerprint;
stale reads at scope close fail closed. Authorization checks current native
graph revision and recorded intent; local simulated commit revalidates again.
External systems, uninstrumented context and external TOCTOU are not covered.
Use a dedicated local provenance database and trusted middleware, not arbitrary
direct SDK writes or untrusted event producers. No production authorization
or security boundary is claimed.

## Ablation and acceptance

PR #13: scoped entity capture, direct JSON vs adapter event replay equivalence,
aborts, stale reads, nested and concurrent scopes, opaque inputs.
PR #14: edge guards and early cutoff (unchanged output vs changed output).
PR #15: query predicates and phantom reads via versioned revalidation.
PR #16: MCP adapter and approved versioning ladder; conditional writes and
idempotency only when downstream supports them.
PR #17: four strategies, irrelevant edit, revocation, cheaper-supplier phantom,
nested same/different output. Compare FP/FN to independent oracle, preserved
decisions, measured overhead and actual calls; no invented savings.

## PR #14 amendment: guarded entity edges

One decision per scope is a permanent invariant. The legacy raw-value API
remains; read_ref/aread_ref/observe_ref return a unique ObservedValue handle.
Scope.guard(handle, definition) attaches declarations to that exact edge.

ResourceObserved and ResourceChanged accept optional content, an explicitly
opted-in full JSON preimage verified against content_hash. Old events retain
identical wire form and replay. Guarded reads must include preimages; corrections
without preimages invalidate rather than preserve. This stores the selected
full payload in the journal: do not opt in with confidential or personal data.
Projection commitments without full payload disclosure are future work.

V1 operators: equals, one_of and relative_tolerance. Paths are restricted to
$.identifier[.identifier...] (no executable expressions). Decimal strings
are bounded to 64 characters, no exponent, no float, exact rational comparisons
with a nonzero baseline; missing/null/type mismatches fail closed. Initial
guards must hold against captured content. All guards on an edge must pass.
Query and decision-output guards remain reserved; child validity is checked
by the native decision edge plus the original output identity. Replacing a
child output after recovery is not yet supported.

Corrections evaluate currently bound guarded edges; passed edges are rebound
in the same transaction to the new native fact version, old justification
retained. Failed edges remain bound to the old version, hence invalid; later
mutations do not silently resurrect them. Result.guard_evaluations stores
GuardEvaluated records, including exact old/new versions and hashes, edge ID,
guard digest and outcome. Outcome is edge-level, not whole-decision validity.
Native replay recomputes the results and state digests; legacy recovery proof
format is unchanged and does not independently certify guard evaluations.
Global revision certificates remain conservative; request a new one after any
journal mutation without calling the model again. No microsecond SLA claimed.

### PR #15 guard audit

Original guard definitions, including decimal baselines, remain fixed through
rebinding. All guards are evaluated for diagnostics; the binding advances only
if every guard passes. New ResourceChanged events opt in via
 guard_diagnostics_version="1.0"; the journal includes ordered per-guard hashes
and PASS/FAIL/UNAVAILABLE outcomes. Legacy events produce the same aggregate
result as before, preserving replay and existing journal hashes.

## PR #15: bounded collection queries and phantom detection

CollectionSnapshot(collection_uri, sequence, members) installs a complete
operator-supplied map of stable member IDs to JSON objects. CollectionChanged
(collection_uri, sequence, member_id, value) applies an upsert or deletion
(null). Sequences must be contiguous; duplicates and stale events are rejected.
Gaps, missing-member deletions and capacity overflow quarantine the collection
and invalidate dependent queries. A complete authoritative snapshot at or
beyond the last received sequence can resynchronize a quarantined collection;
old invalidated decisions are never automatically resurrected. This is not a
source-of-truth connector or a guarantee of external feed completeness.

QueryObserved binds a normalized conjunction of equality/membership filters
to a collection. Its signature includes the collection URI and sorted filter
predicates. The engine materializes a versioned native query fact; the adapter
returns the exact matching member map. A journal-reconstructed subscription
index routes changes only to the relevant collection's queries. No claim of
native indexed lookup complexity: the journal is still replayed per mutation.
A delta that matches neither the old nor the new filter result stops before
invariant evaluation. Ambiguous filter values make the query unavailable;
matching changes recompute the bounded result from captured members.

Query invariants are per-edge guards. exact_set/eq compares a sorted unique
baseline member-ID list. min/gte uses decimal-string baseline, field and a
selected_id; the selected member must still exist at its original price, and
no matching member may be cheaper. Missing or invalid prices fail closed.
The original baseline is immutable. A selected winner leaving, raising its
price, or losing qualification invalidates even if a new minimum is higher.
An unguarded query depends on the entire result. A guard is an explicit
integrator assertion of dependency sufficiency, not inferred model reasoning.
Multiple changed query edges of one decision rebind in one native transaction;
per-edge GuardEvaluated outcomes are journaled and replayed.

API: Middleware.collection_snapshot/collection_changed and Scope.query_ref,
with ordinary scope.guard(handle, definition). Max 512 members and 128 query
subscriptions per collection; 16 filter predicates. Complete snapshots and
query results are journaled, so use synthetic or pre-projected non-sensitive
data. Entity URI observations are independent of this collection stream; an
adapter must explicitly submit entity corrections where appropriate. External
MCP ingestion and reliable source revalidation are PR #16. Portable guard/query
proofs, nested output replacement, and projection allowlists remain separate
follow-ups before the final procurement benchmark. No external atomicity claim.

Example (all data synthetic):

```python
middleware.collection_snapshot("collection://suppliers", sequence=1, members={
    "supplier-a": {"region": "EU", "status": "APPROVED", "unit_price": "42.50"}
})
with middleware.scope("procurement") as scope:
    suppliers = scope.query_ref("collection://suppliers", filters=[
        {"guard_version": "1.0", "type": "equals", "path": "$.region", "expected": "EU"},
        {"guard_version": "1.0", "type": "equals", "path": "$.status", "expected": "APPROVED"}
    ])
    scope.guard(suppliers, {"guard_version": "1.0", "type": "query_invariant",
        "aggregate": "min", "field": "unit_price", "baseline": "42.50",
        "condition": "gte", "selected_id": "supplier-a"})
    scope.record("supplier-selection", action_intent={"simulated": True},
                 output={"selected": "supplier-a"})
middleware.collection_changed("collection://suppliers", sequence=2,
    member_id="supplier-new", value={"region": "EU", "status": "APPROVED", "unit_price": "40.00"})
# The supplier-selection decision is now invalid; fresh authorization is blocked.
```

## PR #16: provenance hardening

The transport-independent reducer lives in provenance_state.py; native writes
are confined to provenance.py. DecisionOutputReplaced copies a newer, valid,
committed scoped decision's dependencies and intent into an existing logical
identity, with compare-and-set on the old output revision. The replacement is
an explicit trusted operator operation, not automatic optimization. Cycles
and invalid replacements fail closed. Direct consumer edges advance only for
identical output hashes or passing declared output guards with hash-bound
preimages; the native child decision dependency is always required. Intermediate
parents keep their own output identity and their validity propagates through
native DAG evaluation. Failed edges are not resurrected by later changes.

ReadResult.projection_paths selects up to 64 distinct scalar leaf paths. The
adapter exposes only that projection and persists only its preimage; the digest
commits to capture_mode, sorted paths and projected value. Missing or non-scalar
fields are omitted; guards must reference a listed path and fail on missing
values. Correction with a different projection contract cannot preserve old
guards. Unguarded projected reads are explicitly reported in DecisionRecorded
results. Full capture remains opt-in. Recipes, URIs, decision outputs, intents
and collection payloads can still contain sensitive data; pre-project collection
rows at the trusted source. No general DLP or PII detection is claimed.

### Portable provenance witness v2

RetractClient.export_provenance_proof(path) exclusively creates a complete
witness of a dedicated provenance history (including its authorized local
simulated execution events). python -m retract.provenance_proof path verifies
it with the standard library alone; optional --expected-digest and
--expected-head pin externally trusted commitments. The verifier reconstructs
resource versions, scopes, guard/query evaluations, collection health,
nested replacement, certificates and final decision statuses; it compares
every claimed event result and uses the independent DAG status oracle.
Canonical witness hashes bind observations, guard definitions and collection
sequences. Missing preimages fail closed; legitimate quarantined witnesses
are valid proofs of blocked/unavailable evidence. Limits: 4096 events, 16 MiB.
Mixed legacy/payment/recovery histories are explicitly unsupported. Native
state commitments are chain-bound but not reconstructed as physical Relate
state digests by this verifier. The reducer/guard semantics are shared pure
code; this is storage-independent replay, not a second independent guard
implementation. An attacker who rewrites an entire coherent history can
construct a different valid witness unless its head/digest is externally
anchored. No source authenticity or real-world execution attestation.

MCP follow-up target: 2026-07-28 stateless protocol (official release notes:
https://blog.modelcontextprotocol.io/posts/2026-07-28/). Operator registry,
validated structuredContent and explicit scope IDs, never trusting tool hints
as authorization. The current PR introduces no network/MCP transport.
