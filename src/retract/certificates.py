"""Local integrity certificates, not digital signatures or authorization tokens."""
from dataclasses import dataclass, asdict
from .domain import digest, Status

@dataclass(frozen=True)
class Certificate:
    action_id: str
    decision: str
    revision: int
    graph_digest: str
    payload_digest: str
    checksum: str

def issue(graph, revision, action_id, decision, payload):
    if not action_id or graph.statuses().get(decision) != Status.VALID:
        raise ValueError("decision is not valid")
    data = dict(action_id=action_id, decision=decision, revision=revision, graph_digest=graph.fingerprint(), payload_digest=digest(payload))
    return Certificate(**data, checksum=digest(data))

def validate(graph, revision, cert, payload):
    try:
        return cert == issue(graph, revision, cert.action_id, cert.decision, payload)
    except (ValueError, TypeError):
        return False

def certificate_digest(cert):
    return digest(asdict(cert))
