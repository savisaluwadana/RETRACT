"""Native Relate graph integration for the causal recovery engine.

Graph snapshots are reconstructed from persisted relationship queries within the
same owning-thread transaction. No secondary database or mutable graph cache.
"""
from dataclasses import asdict
import json
from .store import GraphStore, RevisionConflict
from .journal import append, checked_history, head, HistoryError
from .domain import Decision, Status, digest, canonical
from .storage import rows, write
from .causal import Graph, PREFIX, ref
from .certificates import issue, validate, certificate_digest
from .recovery import optimize, verify
from .proof import create_proof, parse_proof, verify_proof

class CausalStore(GraphStore):
    @staticmethod
    def _snapshot(c):
        facts = {r["id"]: Status.INVALID for r in rows(c, "MATCH (v:FactVersion) RETURN v.id AS id")}
        for r in rows(c, "MATCH (:Fact)-[:CURRENT]->(v:FactVersion) RETURN v.id AS id, v.status AS status"):
            facts[r["id"]] = Status(r["status"])
        groups = {r["key"]: {} for r in rows(c, "MATCH (d:Decision) RETURN d.key AS key")}
        for r in rows(c, "MATCH (d:Decision)-[:HAS_JUSTIFICATION]->(j:Justification) RETURN d.key AS key, j.id AS gid"):
            groups[r["key"]][r["gid"]] = []
        for r in rows(c, "MATCH (d:Decision)-[:HAS_JUSTIFICATION]->(j:Justification)-[:REQUIRES]->(v:FactVersion) RETURN d.key AS key, j.id AS gid, v.id AS dependency"):
            groups[r["key"]][r["gid"]].append(r["dependency"])
        for r in rows(c, "MATCH (d:Decision)-[:HAS_JUSTIFICATION]->(j:Justification)-[:REQUIRES]->(v:Decision) RETURN d.key AS key, j.id AS gid, v.key AS dependency"):
            groups[r["key"]][r["gid"]].append(ref(r["dependency"]))
        return Graph(facts, {k: tuple(sorted(tuple(sorted(g)) for g in v.values())) for k,v in groups.items()})

    def snapshot(self):
        return self.worker.run(self._snapshot)

    @staticmethod
    def _write_groups(c, key, groups, revision):
        for i, group in enumerate(groups):
            group_id = digest([key, revision, i])
            write(c, "MATCH (d:Decision {key: $key}) CREATE (d)-[:HAS_JUSTIFICATION]->(:Justification {id: $id, revision: $revision})", key=key, id=group_id, revision=revision)
            for dependency in group:
                if dependency.startswith(PREFIX):
                    write(c, "MATCH (j:Justification {id: $gid}), (v:Decision {key: $key}) CREATE (j)-[:REQUIRES]->(v)", gid=group_id, key=dependency[len(PREFIX):])
                else:
                    write(c, "MATCH (j:Justification {id: $gid}), (v:FactVersion {id: $id}) CREATE (j)-[:REQUIRES]->(v)", gid=group_id, id=dependency)

    def register(self, decision: Decision, *, expected_revision):
        def command(c):
            self._bump(c, expected_revision)
            graph = self._snapshot(c)
            if decision.key in graph.groups:
                raise ValueError("decision already exists")
            Graph(graph.facts, {**graph.groups, decision.key: decision.groups}).order()
            write(c, "CREATE (:Decision {key: $key})", key=decision.key)
            self._write_groups(c, decision.key, decision.groups, expected_revision+1)
            append(c,expected_revision+1,"register",{"key":decision.key,"groups":decision.groups})
        self.worker.run(command)

    def decision_status(self, key):
        return self.snapshot().statuses()[key]

    def impacted(self, evidence_id):
        return sorted(self.snapshot().affected([evidence_id]))

    def certificate(self, action_id, decision, payload, *, expected_revision=None):
        def command(c):
            revision=self._revision(c)
            if expected_revision is not None and revision!=expected_revision:
                raise RevisionConflict("agent context changed before authorization")
            return issue(self._snapshot(c), revision, action_id, decision, payload)
        return self.worker.run(command)

    def execute(self, cert, payload):
        """Commit only a local simulated record, atomically with validation."""
        checksum = certificate_digest(cert)
        payload_json = canonical(payload)
        payload = json.loads(payload_json)
        payload_hash = digest(payload)
        def command(c):
            previous = rows(c, "MATCH (a:SimulatedAction {id: $id}) RETURN a.certificate AS certificate, a.payload_digest AS payload_digest", id=cert.action_id)
            if previous:
                if len(previous) != 1 or previous[0]["certificate"] != checksum or previous[0]["payload_digest"] != payload_hash:
                    raise ValueError("action ID already used with different content")
                return "ALREADY_COMMITTED"
            revision = self._revision(c)
            if not validate(self._snapshot(c), revision, cert, payload):
                return "BLOCKED"
            self._bump(c, revision)
            write(c, "MATCH (d:Decision {key: $key}) CREATE (a:SimulatedAction {id: $id, certificate: $certificate, payload_digest: $payload_digest, payload_json: $payload, revision: $revision})-[:AUTHORIZED_BY]->(d)", key=cert.decision, id=cert.action_id, certificate=checksum, payload_digest=payload_hash, payload=payload_json, revision=revision+1)
            append(c,revision+1,"execute",{"certificate":asdict(cert),"payload":payload})
            return "COMMITTED"
        return self.worker.run(command)

    def plan(self, targets, options, limit=10000):
        return self.worker.run(lambda c: (self._revision(c), optimize(self._snapshot(c), targets, options, limit)))

    def apply(self, plan, options, *, expected_revision, expected_history_head=None):
        options=tuple(options)
        def command(c):
            if self._revision(c) != expected_revision:
                raise RevisionConflict("stale repair revision")
            if expected_history_head is not None:
                history=checked_history(c,expected_revision)
                if head(c,expected_revision)!=expected_history_head:
                    raise RevisionConflict("branch parent history changed")
            before = self._snapshot(c)
            if not verify(before, plan, options):
                raise ValueError("invalid repair certificate")
            self._bump(c, expected_revision)
            by_id = {o.id: o for o in options}
            for option_id in plan.selected:
                o = by_id[option_id]
                # Keep superseded justification nodes and edges to their evidence.
                write(c, "MATCH (d:Decision {key: $key})-[r:HAS_JUSTIFICATION]->(j:Justification) CREATE (d)-[:RETIRED_JUSTIFICATION]->(j) DELETE r", key=o.decision)
                self._write_groups(c, o.decision, o.groups, expected_revision+1)
            proof = create_proof(before, self._snapshot(c), plan, options, expected_revision)
            write(c, "CREATE (:RecoveryRecord {revision: $revision, graph_digest: $graph, catalog_digest: $catalog, selected_json: $selected, cost: $cost, result: $status, proof_digest: $proof_digest, proof_json: $proof})", revision=expected_revision+1, graph=plan.graph_digest, catalog=plan.catalog_digest, selected=canonical(plan.selected), cost=plan.cost, status=plan.status, proof_digest=proof["digest"], proof=canonical(proof))
            append(c,expected_revision+1,"recover",{"plan":asdict(plan),"catalog":[asdict(o) for o in options]})
            return expected_revision+1
        return self.worker.run(command)

    def recovery_proof(self, revision):
        """Read the committed evidence, independently checking its internal consistency."""
        def command(c):
            records = rows(c, "MATCH (r:RecoveryRecord {revision: $revision}) RETURN r.proof_json AS proof, r.proof_digest AS digest", revision=revision)
            if len(records) != 1 or not records[0]["proof"]:
                raise KeyError("no proof at requested recovery revision")
            proof = parse_proof(records[0]["proof"])
            if proof["digest"] != records[0]["digest"] or not verify_proof(proof):
                raise ValueError("persisted proof failed verification")
            return proof
        return self.worker.run(command)

    def history(self):
        """Consistent command journal and live state check in one transaction."""
        return self.worker.run(lambda c: checked_history(c,self._revision(c)))
