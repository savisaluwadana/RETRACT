# RETRACT

**When facts change, intelligence must change with them.**

Graph-native causal recovery infrastructure for autonomous agents, built with
[Relate](https://github.com/relatedb/relate). RETRACT models the reasons behind
a decision, blocks stale simulated actions, computes a minimum-cost repair
within a declared catalog, and provides independently verifiable recovery
evidence. Its execution history can be replayed into separate native graph
files, compared and promoted under an explicit revision gate.

**Research preview v0.1.0.** Local synthetic execution only; not a production
financial system, external action orchestrator, or authentication service.

## Run in three steps

Python 3.12 and a compatible Relate wheel are required.

```sh
git clone https://github.com/savisaluwadana/RETRACT.git
cd RETRACT
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
retract-studio
```

Open <http://127.0.0.1:8765>. The native scenario is already loaded. Click **Run recovery demo** to revoke the approval and block a stale $100 simulated payment; then click **Recover affected decisions** to select the five-credit backup and verify its proof. Three decisions stay valid during the incident. No key, model download, account or hosted database required. The manual incident controls, Time Machine, Policy Lab and optional live agent challenge remain available.

## Mission Control in action

**Approval revoked.** RETRACT blocks the stale $100 simulated settlement and
highlights the three invalid decisions in the dependency graph.

![Mission Control with a blocked settlement and the affected dependency path](docs/images/mission-control-blocked.png)

**Recovery verified.** The five-credit backup restores all six decisions to a
valid state. The original authorization stays blocked.

![Mission Control showing the committed backup and verified recovery proof](docs/images/mission-control-recovered.png)

[Demo thumbnail](docs/images/demo-thumbnail.png)

## Reproduce the complete acceptance bundle

```sh
retract-release build --out acceptance
retract-release verify --bundle acceptance
python -m retract.submission_check --out submission-demo
```

This creates three native Relate databases, two portable proofs, three reports
and a SHA-256 manifest; verification checks the files and independently
replays the native state on temporary copies. Use a fresh output directory.
An independently trusted manifest digest is needed for authenticity. The submission check also saves the exact demo graph, its proof, a report and replayed graph in submission-demo/. Use a fresh output path.

## Where the native graph lives

The studio uses embedded Relate in persistent single-file mode, because judges can reopen and inspect exactly the graph that produced the incident. Each session creates a fresh `.rl` file under `.retract-lab/` (or the path supplied with `retract-studio --data`). Mission Control displays its absolute file path below the dependency graph. Stop the studio before opening that file from another process. Replace `PATH` with that displayed path:

```sh
python -m retract.history --db "PATH" list
python -m retract.history --db "PATH" verify
```

To inspect a saved graph directly with the installed Relate Python API (read-only):

```python
import relate
with_conn = relate.connect("PATH", read_only=True)
try:
    print(with_conn.execute("MATCH (d:Decision)-[:HAS_JUSTIFICATION]->(j:Justification)-[:REQUIRES]->(v:FactVersion) RETURN d.key, v.id, v.status").fetchall())
    print(with_conn.execute("MATCH (d:Decision)-[:HAS_JUSTIFICATION]->(:Justification)-[:REQUIRES]->(u:Decision) RETURN d.key, u.key").fetchall())
finally:
    with_conn.close()
```

## Architecture

```mermaid
flowchart TD
    A[Agent or operator] --> G[Revision-bound gateway]
    G --> C[Causal reasoning and finite optimizer]
    G --> P[Simulated payment policy]
    C --> R[(Embedded Relate graph)]
    P --> R
    R --> J[Transactional event journal]
    R --> E[Portable recovery proof]
    J --> T[Replay and isolated branches]
    E --> V[Independent verifier]
    T --> U[Mission Control]
    V --> U
```

Relate is the authoritative persistent store. Fact versions and explicit
AND/OR justification relationships drive graph evaluation; a single owning
thread serializes native transactions. The model only selects action IDs.
Payment gates, graph recovery and independent proof validation remain
deterministic. See [architecture and boundaries](docs/architecture.md).

## Reproducible evaluation

Verified baseline: [PR #10 native CI](https://github.com/savisaluwadana/RETRACT/actions/runs/47013681106)
reported **173 passing tests** and 12 correct/reopened native benchmark samples.
This is a historical baseline, not a claim about an untested release commit.

| Decisions | Workload | Median native correction total |
|---:|---|---:|
| 20 | Sparse | 8.43 ms |
| 20 | Dense | 128.22 ms |
| 100 | Sparse | 12.72 ms |
| 100 | Dense | 130.83 ms |

Three samples per combination; dense applies ten corrections, sparse one.
Full journal checks enabled. At these sizes incremental algorithm latency
was slower than full evaluation, despite fewer sparse decision evaluations.
No extrapolation or guaranteed speedup.

```sh
python -m pytest -q
python -m retract.bench --sizes 100,1000,10000
python -m retract.native_bench --sizes 20,100 --repeats 3
```

Install Playwright and Chromium to include browser tests locally:
`python -m pip install playwright` then
`python -m playwright install chromium`. CI installs both explicitly.

## Developer guides

- [SDK and agent gateway](docs/sdk.md)
- [Optional Ollama/OpenAI model adapters](docs/llm.md)
- [Causal recovery semantics](docs/causal-recovery.md)
- [Proof verifier](docs/proof-capsule.md)
- [Time Machine and branch promotion](docs/history.md)
- [Payment policy and compensation](docs/payment-policy.md)
- [Mission Control](docs/mission-control.md)
- [Benchmark methodology](docs/benchmarks.md)
- [Release and submission checklist](docs/release.md)
- [Security model](SECURITY.md)

## License and disclosure

Apache-2.0; see [LICENSE](LICENSE). Relate and other third-party components
retain their own licenses. This project uses AI-assisted development.
The default browser challenge uses a deterministic policy agent, not live
inference. Optional live providers require user configuration. No genuine
financial transaction, external tool callback, or real customer data is used.

Before running a newly journal-enabled version on existing nonempty
pre-journal databases, regenerate a fresh sandbox; no automatic historical
migration is provided.

## Optional Gemini demonstration

Copy `.env.example` to `.env`, set `GEMINI_API_KEY`, and launch
`retract-studio` from the repository root. The custom RETRACT Recovery Agent
uses Gemini only for proposal selection; the engine owns authorization.
The optional Agent Assurance section exposes the optional Gemini 3.8 Flash challenge.
Alternatively run `python -m retract.llm_demo --provider gemini --db gemini-live.rl`.
The no-key deterministic demo remains available. See [model setup](docs/llm.md).

## Provenance middleware (experimental)

See [RFC 0001](docs/rfc/0001-provenance.md) for the transport-neutral event contract and Python scoped read-set adapter. The local engine supports scoped observations, declarative guards, bounded collection queries, nested output replacement, projection allowlists and portable provenance witnesses. MCP and external source revalidation are not required for the submission and are future work.
