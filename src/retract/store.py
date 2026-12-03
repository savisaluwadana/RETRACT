"""Versioned evidence, immutable decision declarations and reverse graph lookup.

M1 supports a single workflow graph. A version replacement invalidates the
old evidence as a current dependency without rewriting the original record.
"""
from .domain import Evidence, Decision, Status, canonical, digest, evaluate
from .storage import TransactionWorker, rows, write
from .journal import append, checked_history
from pathlib import Path
import json

class RevisionConflict(RuntimeError):
    pass

class GraphStore:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.worker = TransactionWorker(str(path))
        try:
            self.worker.run(self._initialize)
        except BaseException:
            self.worker.close()
            raise

    @staticmethod
    def _initialize(c):
        found = rows(c, "MATCH (m:Metadata) RETURN m.revision AS revision")
        if not found:
            write(c, "CREATE (:Metadata {revision: 0, schema_version: 1})")
        elif len(found) != 1:
            raise RuntimeError("invalid metadata cardinality")

    @staticmethod
    def _revision(c):
        return rows(c, "MATCH (m:Metadata) RETURN m.revision AS revision")[0]["revision"]

    @staticmethod
    def _bump(c, expected):
        if GraphStore._revision(c) != expected:
            raise RevisionConflict("graph revision changed")
        checked_history(c, expected)  # reject inconsistent or pre-journal state before mutation
        write(c, "MATCH (m:Metadata) SET m.revision = $revision", revision=expected+1)

    def revision(self):
        return self.worker.run(self._revision)

    def _after_observe(self,c,revision):
        if rows(c,"MATCH (p:PaymentPolicy) RETURN p.config_json AS config"):
            raise ValueError("payment-enabled databases require CausalStore for observations")

    def observe(self, key, value, status=Status.VALID, *, expected_revision):
        if not key:
            raise ValueError("empty fact key")
        status = Status(status)
        payload = canonical(value)
        def command(c):
            self._bump(c, expected_revision)
            e = self._write_observation(c,key,payload,status)
            self._after_observe(c,expected_revision+1)
            append(c,expected_revision+1,"observe",{"key":key,"value":json.loads(payload),"status":status.value})
            return e
        return self.worker.run(command)

    @staticmethod
    def _write_observation(c,key,payload,status):
        old = rows(c, "MATCH (f:Fact {key: $key})-[:CURRENT]->(v:FactVersion) RETURN v.version AS version, v.id AS id", key=key)
        if len(old) > 1:
            raise RuntimeError("multiple current versions")
        version = old[0]["version"]+1 if old else 1
        e = Evidence(key, version, payload, status)
        if old:
            write(c, "MATCH (f:Fact {key: $key})-[r:CURRENT]->(:FactVersion) DELETE r", key=key)
        else:
            write(c, "CREATE (:Fact {key: $key})", key=key)
        write(c, "MATCH (f:Fact {key: $key}) CREATE (f)-[:CURRENT]->(v:FactVersion {id: $id, version: $version, value_json: $value, status: $status})", key=key, id=e.id, version=version, value=payload, status=status.value)
        if old:
            write(c, "MATCH (n:FactVersion {id: $new}), (o:FactVersion {id: $old}) CREATE (n)-[:SUPERSEDES]->(o)", new=e.id, old=old[0]["id"])
        return e

    def register(self, decision: Decision, *, expected_revision):
        def command(c):
            if rows(c,"MATCH (p:PaymentPolicy) RETURN p.config_json AS config"):
                raise ValueError("payment-enabled databases require CausalStore for decisions")
            self._bump(c, expected_revision)
            if rows(c, "MATCH (d:Decision {key: $key}) RETURN d.key AS key", key=decision.key):
                raise ValueError("decision already exists")
            for group in decision.groups:
                for evidence in group:
                    if not rows(c, "MATCH (v:FactVersion {id: $id}) RETURN v.id AS id", id=evidence):
                        raise ValueError("unknown evidence: " + evidence)
            write(c, "CREATE (:Decision {key: $key})", key=decision.key)
            for i, group in enumerate(decision.groups):
                group_id = digest([decision.key, i])
                write(c, "MATCH (d:Decision {key: $key}) CREATE (d)-[:HAS_JUSTIFICATION]->(:Justification {id: $id})", key=decision.key, id=group_id)
                for evidence in group:
                    write(c, "MATCH (j:Justification {id: $group}), (v:FactVersion {id: $id}) CREATE (j)-[:REQUIRES]->(v)", group=group_id, id=evidence)
            append(c,expected_revision+1,"register_legacy",{"key":decision.key,"groups":decision.groups})
        self.worker.run(command)

    def impacted(self, evidence_id):
        return self.worker.run(lambda c: sorted(r["key"] for r in rows(c,
            "MATCH (d:Decision)-[:HAS_JUSTIFICATION]->(:Justification)-[:REQUIRES]->(v:FactVersion {id: $id}) RETURN DISTINCT d.key AS key", id=evidence_id)))

    def decision_status(self, key):
        def command(c):
            supports = rows(c, "MATCH (d:Decision {key: $key})-[:HAS_JUSTIFICATION]->(j:Justification)-[:REQUIRES]->(v:FactVersion) RETURN j.id AS group_id, v.id AS id, v.status AS status", key=key)
            if not supports:
                raise KeyError(key)
            current = {r["id"] for r in rows(c, "MATCH (:Fact)-[:CURRENT]->(v:FactVersion) RETURN v.id AS id")}
            groups, statuses = {}, {}
            for r in supports:
                groups.setdefault(r["group_id"], []).append(r["id"])
                statuses[r["id"]] = Status(r["status"]) if r["id"] in current else Status.INVALID
            return evaluate(tuple(groups.values()), statuses)
        return self.worker.run(command)

    def close(self):
        self.worker.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
