# Integrating an external agent

The public SDK is synchronous and local-first. One client owns one native
database; do not open multiple writable clients against the same file.
Evidence references are pinned to immutable version IDs. A logical decision
reference follows current decision validity. A missing or unknown dependency
does not authorize execution.

```python
from retract import RetractClient, Status, decision_ref, Option
from retract.agent import AgentGateway, ActionSpec, deterministic_agent

with RetractClient("example.rl") as client:
    approval=client.observe("approval", True)
    backup=client.observe("backup", True)
    client.decide("risk", [[approval]])
    client.decide("payment", [[decision_ref("risk")]])
    gate=AgentGateway(client, [
        ActionSpec.simulated("payment-1", "payment", {"simulated": True})
    ])
    proposal=gate.propose(deterministic_agent)
    client.observe("approval", False, status=Status.INVALID)
    assert gate.commit(proposal) == "BLOCKED"
    alternatives=[Option("backup", "risk", ((backup.id,),), 5)]
    previews=client.previews(["risk"], alternatives)
    revision=client.apply(client.plan(["risk"], alternatives))
    client.export_proof(revision, "proof.json")
    assert gate.commit(gate.propose(deterministic_agent)) == "COMMITTED"
```

The agent function receives a copied JSON-compatible action catalog and
returns one action ID. Its observed revision must still match at certificate
issuance; any intervening update rejects the proposal. Its selection is
untrusted; all payloads are defined
by the trusted caller, and the native execution gate revalidates before
recording the simulated action. An external model adapter may implement this
same callable interface, but none is bundled or required. The example is
a deterministic policy agent, not an LLM.

The evidence status is explicitly declared by the trusted caller. A boolean
value alone does not imply validity or invalidity. Observe a revocation with
Status.INVALID. No arbitrary external callback, tool call, or real money
transfer is supported.

Previews use isolated in-memory graph candidates from a single pinned native
snapshot. They do not mutate the live database, and are not durable historical
branches. The optimizer supports multi-target finite catalogs; the preview
API deliberately accepts one target. Applying a plan checks its expected
revision and independent proof before writing.

Run a full agent integration example with:
```sh
python -m retract.agent_demo --db agent.rl --proof agent-proof.json
python -m retract.proof agent-proof.json --db agent.rl
```

All costs, alternative actions and statuses are declared model inputs.
