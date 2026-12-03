"""Native event processor; all state transitions use serialized records.

Scope lifecycle is reconstructed from the existing hash-chained native journal.
Graph writes and event publication are committed together on the owning thread.
No ContextVar, callbacks, provider or transport objects cross this boundary.
"""
from dataclasses import asdict
from .events import parse_event,hash_json,ContractError
from .domain import Evidence,Decision,Status,canonical
from .causal import Graph,ref
from .certificates import issue
from .journal import append,checked_history
from .storage import rows,write

def resource_key(uri):
    return "provenance:resource:"+hash_json(uri)

def decision_key(did):
    return "provenance:decision:"+did

def identity(p):
    return {k:p[k] for k in ("resource_uri","version_token","content_hash","trust_tier","query_signature","revalidation")}

def fingerprint(resource):
    return hash_json(resource["identity"])

class State:
    def __init__(self):
        self.scopes={}; self.observations={}; self.decisions={}; self.resources={}; self.events=set()

    def opened(self,sid):
        scope=self.scopes.get(sid)
        if scope is None or scope["status"]!="open": raise ContractError("scope is not open")
        return scope

    def put_resource(self,data):
        uri=data["resource_uri"]; old=self.resources.get(uri)
        generation=old["generation"]+1 if old else 1
        record={"identity":data,"generation":generation}
        self.resources[uri]=record
        return record

    def transition(self,e,revision):
        """Pure event reduction. Return deterministic native mutation instructions."""
        if e["event_id"] in self.events: raise ContractError("duplicate event ID")
        p=e["payload"]; kind=e["kind"]; effects=[]
        if kind=="ScopeOpened":
            sid=p["scope_id"]; parent=p["parent_scope_id"]
            if sid in self.scopes: raise ContractError("duplicate scope")
            if parent is not None:
                ps=self.opened(parent)
                if ps["decision"] is not None: raise ContractError("parent scope is sealed")
            self.scopes[sid]={"parent":parent,"status":"open","reads":[],"decision":None}
        elif kind=="ResourceObserved":
            scope=self.opened(p["scope_id"]); oid=p["observation_id"]; uri=p["resource_uri"]
            if scope["decision"] is not None or oid in self.observations: raise ContractError("sealed scope or duplicate observation")
            data=identity(p); old=self.resources.get(uri)
            if uri.startswith("decision://"):
                child=self.decisions.get(uri[len("decision://"):])
                if child is None or child["revision"] is None or self.scopes[child["scope_id"]]["status"]!="committed":
                    raise ContractError("child output is not committed")
                if child["scope_id"]==p["scope_id"] or data!=self.resources[uri]["identity"]:
                    raise ContractError("child output identity mismatch")
            if old is None:
                record=self.put_resource(data); effects.append(("observe",record))
            elif old["identity"]!=data:
                raise ContractError("resource changed; ingest explicit correction before observing")
            else: record=old
            self.observations[oid]={"scope":p["scope_id"],"resource":record}
            scope["reads"].append(oid)
        elif kind=="DecisionRecorded":
            scope=self.opened(p["scope_id"]); did=p["decision_id"]
            if scope["decision"] is not None or did in self.decisions: raise ContractError("duplicate decision or sealed scope")
            if any(s["parent"]==p["scope_id"] and s["status"]=="open" for s in self.scopes.values()):
                raise ContractError("close nested scopes before recording decision")
            if {d["observation_id"] for d in p["dependencies"]}!=set(scope["reads"]):
                raise ContractError("decision must bind complete scoped read-set")
            self.decisions[did]={**p,"revision":None}; scope["decision"]=did
        elif kind=="ScopeClosed":
            scope=self.opened(p["scope_id"]); did=scope["decision"]
            if any(s["parent"]==p["scope_id"] and s["status"]=="open" for s in self.scopes.values()):
                raise ContractError("nested scope still open")
            if p["status"]=="committed":
                if did is None: raise ContractError("committed scope requires decision")
                d=self.decisions[did]; deps=set()
                for item in d["dependencies"]:
                    r=self.observations[item["observation_id"]]["resource"]; uri=r["identity"]["resource_uri"]
                    if r!=self.resources[uri]: raise ContractError("stale scoped read")
                    deps.add(Evidence(resource_key(uri),r["generation"],"",Status.VALID).id)
                    if uri.startswith("decision://"): deps.add(ref(decision_key(uri[len("decision://"):])))
                effects.append(("register",Decision(decision_key(did),(tuple(sorted(deps)),))))
                d["revision"]=revision
                output={"resource_uri":"decision://"+did,"version_token":str(revision),"content_hash":d["output_hash"],"trust_tier":"native","query_signature":None,"revalidation":None}
                effects.append(("observe",self.put_resource(output)))
            scope["status"]=p["status"]
        elif kind=="ResourceChanged":
            uri=p["resource_uri"]; old=self.resources.get(uri); data=identity(p)
            if uri.startswith("decision://"): raise ContractError("decision outputs are engine-owned")
            if old is None or fingerprint(old)!=p["previous_fingerprint"]: raise ContractError("stale or unknown resource correction")
            if old["identity"]==data: raise ContractError("unchanged resource")
            if old["identity"]["trust_tier"]=="native" and data["trust_tier"]=="native" and old["identity"]["version_token"]==data["version_token"]:
                raise ContractError("native version reused for different content")
            effects.append(("observe",self.put_resource(data)))
        elif kind=="AuthorizationRequested":
            # Authorization is resolved against the native graph in the same transaction.
            effects.append(("authorize",p))
        self.events.add(e["event_id"])
        return effects

def restore(history):
    state=State()
    for entry in history:
        b=entry["body"]
        if b["kind"]=="provenance":
            state.transition(parse_event(b["payload"]["event"]),b["revision"])
    return state

def apply_event(store,event,*,expected_revision):
    e=parse_event(event)
    def command(c):
        previous=checked_history(c,expected_revision)
        state=restore(previous)
        # A new event, its graph mutations and the journal are one transaction.
        store._bump(c,expected_revision)
        revision=expected_revision+1
        effects=state.transition(e,revision)
        result={"event_id":e["event_id"],"revision":revision}
        for kind,item in effects:
            if kind=="observe":
                data=item["identity"]; key=resource_key(data["resource_uri"])
                status=Status.UNKNOWN if data["trust_tier"]!="native" or data["query_signature"] is not None else Status.VALID
                # Only native local observations are eligible in PR #13; snapshot
                # revalidation and query semantics must be implemented first.
                observed=store._write_observation(c,key,canonical(data),status)
                if observed.version!=item["generation"]: raise ContractError("resource generation mismatch")
                store._after_observe(c,revision)
            elif kind=="register":
                graph=store._snapshot(c)
                if item.key in graph.groups: raise ContractError("duplicate native decision")
                Graph(graph.facts,{**graph.groups,item.key:item.groups}).order()
                write(c,"CREATE (:Decision {key: $key})",key=item.key)
                store._write_groups(c,item.key,item.groups,revision)
            elif kind=="authorize":
                d=state.decisions.get(item["decision_id"])
                result["outcome"]="BLOCKED"
                if (d is not None and d["revision"] is not None and state.scopes[d["scope_id"]]["status"]=="committed"
                    and item["revision_token"]==expected_revision and canonical(item["action_intent"])==canonical(d["action_intent"])
                    and all(state.observations[dep["observation_id"]]["resource"]==state.resources[state.observations[dep["observation_id"]]["resource"]["identity"]["resource_uri"]] for dep in d["dependencies"])):
                    graph=store._snapshot(c)
                    expected_deps=set()
                    for dep in d["dependencies"]:
                        resource=state.observations[dep["observation_id"]]["resource"]
                        uri=resource["identity"]["resource_uri"]
                        expected_deps.add(Evidence(resource_key(uri),resource["generation"],"",Status.VALID).id)
                        if uri.startswith("decision://"):
                            expected_deps.add(ref(decision_key(uri[len("decision://"):])))
                    if (graph.groups.get(decision_key(item["decision_id"]))==(tuple(sorted(expected_deps)),)
                        and graph.statuses().get(decision_key(item["decision_id"]))==Status.VALID):
                        cert=issue(graph,revision,item["action_id"],decision_key(item["decision_id"]),item["action_intent"])
                        result.update(outcome="AUTHORIZED",certificate=asdict(cert))
        append(c,revision,"provenance",{"event":e,"result":result})
        return result
    return store.worker.run(command)
