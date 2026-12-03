"""Public local SDK. Explicit evidence IDs; no arbitrary callback execution."""
from dataclasses import dataclass
from pathlib import Path
from .causal import Graph, ref
from .causal_store import CausalStore
from .certificates import Certificate
from .domain import Decision, Evidence, Status
from .recovery import Option, Plan, apply_options, verify
from .storage import rows
from .proof import write_proof
from . import history as timeline

@dataclass(frozen=True)
class ProposedRecovery:
    revision: int
    plan: Plan
    catalog: tuple[Option, ...]

@dataclass(frozen=True)
class Preview:
    revision: int
    source_digest: str
    candidate_digest: str
    before: dict[str, Status]
    after: dict[str, Status]
    cost: int
    valid: bool
    invalidated: tuple[str, ...]
    restored: tuple[str, ...]

def decision_ref(key: str) -> str:
    if not isinstance(key, str) or not key:
        raise ValueError("decision key required")
    return ref(key)

def _groups(groups):
    result=[]
    for group in groups:
        refs=[]
        for item in group:
            if isinstance(item,Evidence):
                refs.append(item.id)
            elif isinstance(item,str) and item:
                refs.append(item)
            else:
                raise TypeError("dependency must be Evidence or explicit graph reference")
        result.append(tuple(refs))
    return tuple(result)

class RetractClient:
    """Own one local database per client. No concurrent external writers.

    Default expected revisions are sampled before a command. Competing writes
    may raise RevisionConflict; callers must re-read rather than silently retry.
    """
    def __init__(self, path: str | Path):
        self._store=CausalStore(path)

    @property
    def revision(self) -> int:
        return self._store.revision()

    def observe(self,key,value,*,status=Status.VALID,expected_revision=None) -> Evidence:
        return self._store.observe(key,value,status,expected_revision=self.revision if expected_revision is None else expected_revision)

    def current(self,key) -> Evidence:
        def command(c):
            found=rows(c,"MATCH (f:Fact {key: $key})-[:CURRENT]->(v:FactVersion) RETURN v.version AS version, v.value_json AS value, v.status AS status, v.id AS id",key=key)
            if len(found)!=1:
                raise KeyError("missing or ambiguous current evidence: "+key)
            r=found[0]
            evidence=Evidence(key,r["version"],r["value"],Status(r["status"]))
            if evidence.id!=r["id"]:
                raise ValueError("inconsistent evidence identifier")
            return evidence
        return self._store.worker.run(command)

    def decide(self,key,groups,*,expected_revision=None) -> Decision:
        decision=Decision(key,_groups(groups))
        self._store.register(decision,expected_revision=self.revision if expected_revision is None else expected_revision)
        return decision

    def ingest_event(self,event,*,expected_revision):
        """Submit a normalized provenance event, including serialized JSON."""
        return self._store.provenance_event(event,expected_revision=expected_revision)

    def statuses(self):
        return self._store.snapshot().statuses()

    def impacted(self,evidence: Evidence | str):
        return tuple(self._store.impacted(evidence.id if isinstance(evidence,Evidence) else evidence))

    def context(self):
        """Atomically capture the decision statuses and their graph revision."""
        return self._store.worker.run(lambda c:(self._store._revision(c),self._store._snapshot(c).statuses()))

    def authorize(self,action_id,decision: Decision | str,payload,*,expected_revision=None) -> Certificate:
        return self._store.certificate(action_id,decision.key if isinstance(decision,Decision) else decision,payload,expected_revision=expected_revision)

    def execute(self,certificate: Certificate,payload):
        """Record a simulated action only; no user-defined callback is invoked."""
        return self._store.execute(certificate,payload)

    def plan(self,targets,options,*,limit=10000):
        options=tuple(options)
        revision,plan=self._store.plan(tuple(targets),options,limit)
        return ProposedRecovery(revision,plan,options)

    def previews(self,targets,options,*,limit=100):
        """Evaluate isolated single-option scenarios against one pinned snapshot.

        Preview is deliberately limited to one target and one replacement per
        branch; multi-target optimization remains available through plan().
        """
        targets=tuple(targets)
        options=tuple(options)
        if len(targets)!=1 or not options or len(options)>limit or limit>1000 or limit<1:
            raise ValueError("preview requires one target and bounded alternatives")
        if len({o.id for o in options})!=len(options):
            raise ValueError("duplicate option IDs")
        revision,graph=self._store.worker.run(lambda c:(self._store._revision(c),self._store._snapshot(c)))
        target=targets[0]
        before=graph.statuses()
        if target not in before:
            raise ValueError("unknown target")
        required={target}|{k for k,v in before.items() if v==Status.VALID}
        output=[]
        for option in options:
            if option.decision!=target or type(option.cost) is not int or option.cost<0:
                raise ValueError("invalid preview option")
            candidate=apply_options(graph,[option])
            try:
                after=candidate.statuses()
            except ValueError:
                after={}
            valid=bool(after) and all(after[k]==Status.VALID for k in required)
            output.append((option.id,Preview(revision,graph.fingerprint(),candidate.fingerprint(),dict(before),after,option.cost,valid,
                tuple(sorted(k for k in after if before[k]==Status.VALID and after[k]!=Status.VALID)),
                tuple(sorted(k for k in after if before[k]!=Status.VALID and after[k]==Status.VALID)))))
        return tuple(output)

    def apply(self,recovery: ProposedRecovery):
        return self._store.apply(recovery.plan,recovery.catalog,expected_revision=recovery.revision)

    def proof(self,revision):
        return self._store.recovery_proof(revision)

    def export_proof(self,revision,path):
        write_proof(path,self.proof(revision))

    def configure_payments(self,policy,*,expected_revision=None):
        return self._store.configure_payments(policy,expected_revision=self.revision if expected_revision is None else expected_revision)

    def payment_report(self):
        return self._store.payment_report()

    def remediate(self,action_id,mode,*,expected_revision=None):
        return self._store.remediate(action_id,mode,expected_revision=self.revision if expected_revision is None else expected_revision)

    def export_provenance_proof(self,path):
        """Export a complete provenance-only witness, verified without Relate."""
        from .provenance_proof import build
        from .events import canonical_bytes
        proof=build(self.history())
        with Path(path).open("xb") as f:
            f.write(canonical_bytes(proof)+b"\n")
        return proof

    def history(self):
        return self._store.history()

    def verify_history(self):
        return timeline.verify_replay(self._store)

    def fork(self,destination,*,at_revision=None):
        return timeline.fork(self._store,destination,at_revision=at_revision)

    def compare_branch(self,branch):
        return timeline.compare(self._store,branch)

    def promote_branch(self,branch):
        return timeline.promote(self._store,branch)

    def close(self):
        self._store.close()

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()
