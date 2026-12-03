"""Transactional command history and deterministic state commitments.

Hashes detect inconsistency, not malicious replacement of a whole history.
State hashing scans the modeled graph; intentionally correctness-first.
"""
import json
from dataclasses import asdict
from .domain import canonical,digest
from .storage import rows,write

GENESIS="0"*64

class HistoryError(ValueError):
    pass

# Explicit projections keep the digest independent of physical node IDs,
# database file layout and query result ordering.
QUERIES={
    "facts":"MATCH (f:Fact) RETURN f.key AS key",
    "versions":"MATCH (v:FactVersion) RETURN v.id AS id, v.version AS version, v.value_json AS value, v.status AS status",
    "current":"MATCH (f:Fact)-[:CURRENT]->(v:FactVersion) RETURN f.key AS key, v.id AS id",
    "supersedes":"MATCH (n:FactVersion)-[:SUPERSEDES]->(o:FactVersion) RETURN n.id AS newer, o.id AS older",
    "decisions":"MATCH (d:Decision) RETURN d.key AS key",
    "groups":"MATCH (j:Justification) RETURN j.id AS id, j.revision AS revision",
    "active":"MATCH (d:Decision)-[:HAS_JUSTIFICATION]->(j:Justification) RETURN d.key AS key, j.id AS id",
    "retired":"MATCH (d:Decision)-[:RETIRED_JUSTIFICATION]->(j:Justification) RETURN d.key AS key, j.id AS id",
    "fact_dependencies":"MATCH (j:Justification)-[:REQUIRES]->(v:FactVersion) RETURN j.id AS group_id, v.id AS id",
    "decision_dependencies":"MATCH (j:Justification)-[:REQUIRES]->(d:Decision) RETURN j.id AS group_id, d.key AS key",
    "actions":"MATCH (a:SimulatedAction) RETURN a.id AS id, a.certificate AS certificate, a.payload_digest AS payload_digest, a.payload_json AS payload, a.revision AS revision",
    "authorizations":"MATCH (a:SimulatedAction)-[:AUTHORIZED_BY]->(d:Decision) RETURN a.id AS id, d.key AS key",
    "recoveries":"MATCH (r:RecoveryRecord) RETURN r.revision AS revision, r.graph_digest AS graph, r.catalog_digest AS catalog, r.selected_json AS selected, r.cost AS cost, r.result AS result, r.proof_digest AS proof_digest, r.proof_json AS proof"
}

# Omit empty extension projections to preserve PR #6 journal digests.
POLICY_QUERIES={
    "payment_policy":"MATCH (p:PaymentPolicy) RETURN p.config_json AS config",
    "ledger_postings":"MATCH (p:LedgerPosting) RETURN p.id AS id, p.account AS account, p.delta AS delta, p.action_id AS action_id, p.kind AS kind",
    "remediations":"MATCH (r:Remediation) RETURN r.action_id AS action_id, r.status AS status, r.reason AS reason, r.detected_revision AS detected_revision, r.resolved_revision AS resolved_revision"
}

def state_digest(c):
    data={name:sorted((dict(row) for row in rows(c,query)),key=canonical) for name,query in QUERIES.items()}
    for name,query in POLICY_QUERIES.items():
        result=sorted((dict(row) for row in rows(c,query)),key=canonical)
        if result:
            data[name]=result
    return digest(data)

def head(c,revision):
    if revision==0:
        return GENESIS
    records=rows(c,"MATCH (e:HistoryEvent {revision: $revision}) RETURN e.hash AS hash",revision=revision)
    if len(records)!=1:
        raise HistoryError("missing or ambiguous event; legacy databases require a fresh journal-enabled run")
    return records[0]["hash"]

def append(c,revision,kind,payload):
    """Call after the modeled mutation but inside its transaction."""
    previous=head(c,revision-1)
    if rows(c,"MATCH (e:HistoryEvent {revision: $revision}) RETURN e.hash AS hash",revision=revision):
        raise HistoryError("duplicate history revision")
    body={"revision":revision,"kind":kind,"payload":payload,"previous":previous,"state_digest":state_digest(c)}
    envelope={"body":body,"hash":digest(body)}
    write(c,"CREATE (:HistoryEvent {revision: $revision, hash: $hash, body_json: $body})",revision=revision,hash=envelope["hash"],body=canonical(body))
    return envelope

def events(c):
    records=rows(c,"MATCH (e:HistoryEvent) RETURN e.revision AS revision, e.hash AS hash, e.body_json AS body")
    result=[]
    for record in sorted(records,key=lambda r:r["revision"]):
        body=json.loads(record["body"])
        if body["revision"]!=record["revision"]:
            raise HistoryError("event revision mismatch")
        result.append({"body":body,"hash":record["hash"]})
    return result

def verify_chain(history,expected_revision=None):
    previous=GENESIS
    for revision,event in enumerate(history,1):
        if set(event)!={"body","hash"}:
            raise HistoryError("invalid event envelope")
        body=event["body"]
        if set(body)!={"revision","kind","payload","previous","state_digest"} or type(body["revision"]) is not int or body["revision"]!=revision or body["previous"]!=previous or digest(body)!=event["hash"]:
            raise HistoryError("invalid history chain at revision "+str(revision))
        if body["kind"] not in ("observe","register","register_legacy","execute","recover","configure_payments","remediate","provenance"):
            raise HistoryError("unknown history command")
        if not isinstance(body["payload"],dict) or not isinstance(body["state_digest"],str) or len(body["state_digest"])!=64:
            raise HistoryError("malformed event payload or digest")
        previous=event["hash"]
    if expected_revision is not None and len(history)!=expected_revision:
        raise HistoryError("history length does not match database revision")
    return previous

def checked_history(c,revision):
    history=events(c)
    verify_chain(history,revision)
    if history and history[-1]["body"]["state_digest"]!=state_digest(c):
        raise HistoryError("live modeled state does not match journal head")
    if not history and any(rows(c,query) for query in (*QUERIES.values(),*POLICY_QUERIES.values())):
        raise HistoryError("unexpected modeled state at genesis")
    return history
