# Milestone contract

PR #1–5 delivered native graph persistence, causal recovery, independent proof,
initial studio and SDK; PR #6 added history and branches; PR #7 added policy
and compensation; PR #8 added optional live-model adapters; PR #9 integrated
Mission Control; PR #10 added native performance and reliability gates.
PR #11 prepares v0.1.0 for release.

The PR #10 baseline reported 173 passing tests. Final acceptance requires
the release commit's own tests, clean packages and human acceptance. See
[release checklist](release.md) and [architecture](architecture.md).

Design constraints: native Relate is authoritative; one owning transaction
worker; explicit evidence dependencies; no real external effects; finite
catalog optimality only; independent proof and replay; report measurements
and limitations honestly. No immutable decision output versioning,
distributed consistency, production policy engine or authenticated evidence
is claimed.
