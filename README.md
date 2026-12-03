# RETRACT

Graph-native causal recovery infrastructure for autonomous intelligence.

Development preview: native Relate foundation plus transitive causal reasoning,
local stale-action checks and finite minimum-cost recovery.

## Run

Requires Python 3.12 and a compatible native Relate wheel.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
python -m retract.challenge --db challenge.rl
```

Use a fresh path. The sandbox revokes evidence, blocks a stale action, preserves
an alternative justification, verifies a recovery plan and commits a new
simulated action. No LLM API key or external financial transaction is involved.

Read [causal recovery semantics](docs/causal-recovery.md) and the
[milestone contract](docs/milestones.md). Relate is authoritative; graph
snapshots are loaded from native Cypher queries. Native CI is the release gate.

AI-assisted development is used. Current limitations and incomplete features
are documented explicitly; no benchmark or test-pass claims are made here.

## Portable recovery proof

```sh
python -m retract.challenge --db new-challenge.rl --proof recovery.json
python -m retract.proof recovery.json
python -m retract.proof recovery.json --db new-challenge.rl
python -m retract.bench
```

See [proof semantics and limitations](docs/proof-capsule.md).
The standalone verifier uses the explicit model and catalog; it does not
assert authenticity or real-world correctness.

## Interactive challenge studio

After installation, run `retract-studio` and open http://127.0.0.1:8765.
Seed the lab, revoke approval, plan, apply, verify, and challenge the proof.
All graph and recovery results come from the same native Relate engine.
The local-only server intentionally does not support public deployment or
multi-user access. Each seed creates a new database under .retract-lab/.
The benchmark measures Python algorithms, not Relate I/O.
See [studio documentation](docs/studio.md).

## Python SDK and agent integration

Use `from retract import RetractClient` to register observations and explicit
justifications, authorize simulated actions, preview isolated alternatives,
and apply independently verified recovery plans. See [SDK guide](docs/sdk.md).

```sh
python -m retract.agent_demo --db agent.rl --proof agent-proof.json
python -m retract.proof agent-proof.json --db agent.rl
```

The included policy agent is deterministic; external models may implement the
same proposal interface. No arbitrary external actions are executed.

## Time Machine and counterfactual branches

New databases persist a transactional command journal. Reconstruct and verify
historical execution in a separate native Relate database:

```sh
python -m retract.history --db agent.rl verify
python -m retract.history --db agent.rl replay --at 6 --out historical.rl
python -m retract.history --db agent.rl fork --at 6 --out branch.rl
```

See [history and branch semantics](docs/history.md). Existing nonempty
pre-journal databases must be regenerated for journal-enabled mutations.

## Policy-aware simulated payments

Run `python -m retract.payment_demo --db payments.rl` to see committed
transfer remediation, reversible compensation, irreversible escalation and
native journal replay. See [payment policy semantics](docs/payment-policy.md).

## Live language-model integration (optional)

`python -m retract.llm_demo --db model-demo.rl` runs a deterministic, no-key
payment challenge. Use `--provider ollama --model MODEL` or
`--provider openai --model MODEL` for real proposal selection. Models cannot
modify evidence or execute tools; deterministic native gates remain authoritative.
See [model integration and limitations](docs/llm.md).

Mission Control now includes historical revision inspection, native branch
comparison, verified optimal promotion, interactive payment remediation and
an agent challenge. See [Mission Control guide](docs/mission-control.md).

## Reproducible benchmarks

```sh
python -m retract.bench --sizes 100,1000,10000
python -m retract.native_bench --sizes 20,100 --repeats 3
```

See [benchmark methodology and limitations](docs/benchmarks.md). Native
writes include the complete journal checks; no benchmark shortcut is used.
