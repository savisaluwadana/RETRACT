# RETRACT

Graph-native causal recovery infrastructure for autonomous intelligence.

**Development stage: M0/M1 draft.** This first milestone introduces native
Relate persistence, versioned facts, explicit AND/OR justification groups,
reverse dependency lookup, optimistic revision checks and serialized transactions.
It does not yet implement transitive decision dependencies, action execution,
recovery optimization, certificates, branching or benchmarking.

## Run

Requires Python 3.12 and a compatible native Relate wheel.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
retract --db execution.rl demo
```

Use a fresh database path for the demo. Two decisions start valid; retracting
the primary approval invalidates the primary-only decision but preserves the
decision with an independent alternative. The output is computed from actual
Relate relationships, not fixed UI values.

## Architecture

One connection, owned by a dedicated worker thread; each command is a complete
transaction. FactVersion records are immutable; CURRENT edges select the current
version. Justification groups are AND internally and OR across groups. A
superseded evidence version cannot authorize a current decision.

The first release targets controlled local workflows, not production financial
transactions or unrestricted AI reasoning. No API key is required.

See [the milestone contract](docs/milestones.md). Database API reference:
https://relatedb.ai/docs/guides/embed/python/

AI-assisted development is used; all native behavior must be independently
verified by tests before release.
