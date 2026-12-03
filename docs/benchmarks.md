# Reproducible evaluation

Two benchmark families must not be confused.

1. Algorithm-only: python -m retract.bench --sizes 100,1000,10000
   measures a seeded sparse/dense workload in memory. Selective evaluation
   still builds reverse dependencies and traverses a topological order.
2. Native: python -m retract.native_bench --sizes 20,100 --repeats 3
   uses a fresh Relate file per sample, the real SDK, full transactional
   journal checks, and native relationship queries. It measures observation,
   registration, correction, snapshot materialization, journal validation,
   and separately timed in-memory evaluation. Each sample checks an
   independent oracle and reopens the database to compare state and journal.

Use --replay to additionally time full replay. Native 1000 and larger graphs
are optional longer runs; do not extrapolate from smaller measurements.
Current journal validation and digest computation scan the modeled state on
each write, so sequential bulk ingestion has superlinear aggregate cost.
Full replay is intentionally correctness-first. Native correction records a
new fact version; incremental evaluation is computed from before/after
snapshots, not a claim that the database persists only the affected decisions.

Every sample reports seed, affected count, actual raw timings, logical
decision evaluation counts, database file size after close, correctness and
reopen result. Aggregates use median and nearest-rank p95; at small sample
counts p95 is the maximum, not a reliable tail-latency estimate. Hardware,
Python and Relate versions are included. CI captures raw JSON as an artifact
and prints concise measured summaries. Do not compare different machines
without controlling workloads and environment. No speedup or native
large-scale capacity is guaranteed.

The test suite includes randomized two-target exact-search comparison,
deep-chain evaluation, cycles, malformed recovery options, concurrent
correction versus action commit, and fault injection after journal append
for both recovery and payment commits. The simulated ledger and graph must
roll back atomically. These tests do not establish correctness for every
possible input or real financial operation.
