# Time Machine: persistent native event journal

New databases record every successful observe, decision registration, simulated
action commit and recovery mutation in a HistoryEvent node in the same
transaction as the modeled state change. Blocked/duplicate actions, read-only
queries and failed commands do not advance revision or create events.

Each event binds its command, revision, predecessor hash and deterministic
digest of the modeled graph (including fact values, version/current links,
active and retired justifications, simulated action records and recovery
proofs). Verification first checks the chain and live modeled state, then
re-executes each command in a new native Relate database and compares the
generated event/state digest at every revision. No physical file-byte equality
is claimed.

```sh
python -m retract.agent_demo --db execution.rl --proof proof.json
python -m retract.history --db execution.rl list
python -m retract.history --db execution.rl verify
python -m retract.history --db execution.rl replay --at 6 --out historical.rl
python -m retract.history --db execution.rl fork --out alternative.rl --at 6
python -m retract.history --db execution.rl compare --branch alternative.rl
```

A branch is a separate native database reconstructed from a verified journal
prefix, with a persisted origin revision/head. Open it through RetractClient
and experiment independently. Only a single verified recovery event from an
exact current parent head is promotable; historical, unrelated or multi-event
branches are not merged. Promotion validates parent revision and chain head
inside the same transaction as recovery application. Do not open two writable
clients on the same database file.

```python
with RetractClient("parent.rl") as parent:
    branch = parent.fork("candidate.rl")
    with RetractClient(branch.path) as candidate:
        candidate.apply(candidate.plan(targets, options))
    print(parent.compare_branch(branch))
    parent.promote_branch(branch)
```

Every revision-advancing command first checks the existing chain and modeled
state; detected tampering fails closed before writing. The integration suite
also exercises abrupt process exit after commit and inside an uncommitted
transaction. This is correctness-first: full modeled state hashing and replay are expensive,
not an incremental persistence performance claim. Journal hashes are not
signatures, and a fully rewritten internally consistent history is not
detectable without an independently trusted head. Branch metadata is excluded
from the modeled state hash, but its origin is checked against the prefix.
Authorization attempts and wall-clock timestamps are not journaled. Failed
replay leaves a partial diagnostic database at the requested fresh path.
Pre-journal nonempty databases remain readable, but mutation and replay fail
closed rather than invent historical evidence; use a fresh journal-enabled
run. No automatic migration or external financial effect is supported.
