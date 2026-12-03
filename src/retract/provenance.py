"""Native event processor; all state transitions use serialized records.

Scope lifecycle is reconstructed from the existing hash-chained native journal.
Graph writes and event publication are committed together on the owning thread.
No ContextVar, callbacks, provider or transport objects cross this boundary.
"""
from dataclasses import asdict
from .events import parse_event,hash_json,ContractError
from .guards import evaluate_guard
from .collections import MAX_MEMBERS,MAX_QUERIES,normalized_filter,matches,select_members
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

def bound_deps(d):
    deps=set()
    for resource in d["bindings"].values():
        uri=resource["identity"]["resource_uri"]
        deps.add(Evidence(resource_key(uri),resource["generation"],"",Status.VALID).id)
        if uri.startswith("decision://"): deps.add(ref(decision_key(uri[len("decision://"):])))
    return tuple(sorted(deps))

def eligible(resource):
    data=resource["identity"]
    return data["trust_tier"]=="native" and (data["query_signature"] is None or resource.get("query_managed") is True)

class State:
    def __init__(self):
        self.scopes={}; self.observations={}; self.decisions={}; self.resources={}; self.events=set()
        self.collections={}; self.subscriptions={}; self.query_edges={}

    def opened(self,sid):
        scope=self.scopes.get(sid)
        if scope is None or scope["status"]!="open": raise ContractError("scope is not open")
        return scope

    def put_resource(self,data,*,query_managed=False):
        uri=data["resource_uri"]; old=self.resources.get(uri)
        generation=old["generation"]+1 if old else 1
        record={"identity":data,"generation":generation}
        if query_managed: record["query_managed"]=True
        self.resources[uri]=record
        return record

    def _query_identity(self,query,sequence,members):
        return {"resource_uri":query["uri"],"version_token":str(sequence) if members is not None else None,
            "content_hash":hash_json(members) if members is not None else None,
            "trust_tier":"native" if members is not None else "unverifiable",
            "query_signature":query["signature"],"revalidation":None}

    def _update_queries(self,uri,sequence,*,before=None,after=None,resync=False):
        collection=self.collections[uri]; effects=[]; prior={}
        for signature,q in sorted(self.subscriptions.get(uri,{}).items()):
            old=self.resources[q["uri"]]
            if not collection["healthy"]:
                gate="UNAVAILABLE"; members=None
            elif resync or q["members"] is None:
                gate="RESCAN"; members=select_members(collection["members"],q["filter"])
            else:
                a,b=matches(before,q["filter"]),matches(after,q["filter"])
                if a is False and b is False:
                    effects.append(("query",{"query_signature":signature,"filter_gate":"NO_MATCH","outcome":"UNCHANGED"}))
                    continue
                gate="UNAVAILABLE" if a is None or b is None else "MATCHED"
                members=select_members(collection["members"],q["filter"])
            if members==q["members"]:
                effects.append(("query",{"query_signature":signature,"filter_gate":gate,"outcome":"UNCHANGED"}))
                continue
            data=self._query_identity(q,sequence,members)
            new=self.put_resource(data,query_managed=True)
            q["members"]=members
            effects.append(("observe",new))
            effects.append(("query",{"query_signature":signature,"filter_gate":gate,
                "outcome":"CHANGED" if members is not None else "UNAVAILABLE",
                "from_hash":old["identity"]["content_hash"],"to_hash":data["content_hash"]}))
            for did in sorted(self.query_edges.get(q["uri"],())):
                d=self.decisions[did]
                if d["revision"] is None: continue
                for dep in d["dependencies"]:
                    oid=dep["observation_id"]
                    if not dep["guards"] or d["bindings"][oid]!=old: continue
                    available=eligible(old) and eligible(new)
                    individual=[{"index":i,"guard_hash":hash_json(g),"outcome":("PASS" if evaluate_guard(g,members) else "FAIL") if available else "UNAVAILABLE"} for i,g in enumerate(dep["guards"])]
                    passed=available and all(g["outcome"]=="PASS" for g in individual)
                    effects.append(("guard",{"kind":"GuardEvaluated","edge_id":hash_json([did,oid]),"decision_id":did,
                        "observation_id":oid,"from_version":old["identity"]["version_token"],"to_version":data["version_token"],
                        "from_hash":old["identity"]["content_hash"],"to_hash":data["content_hash"],
                        "guard_hash":hash_json(dep["guards"]),"guard_results":individual,
                        "outcome":"PRESERVED" if passed else "INVALIDATED"}))
                    if passed:
                        prior.setdefault(did,bound_deps(d))
                        d["bindings"][oid]=new
        # A single mutation can hit multiple query edges of one decision.
        # Publish exactly one complete justification replacement per decision.
        for did,old_deps in sorted(prior.items()):
            effects.append(("rebind",(decision_key(did),old_deps,bound_deps(self.decisions[did]))))
        return effects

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
        elif kind=="CollectionSnapshot":
            uri=p["collection_uri"]; sequence=p["sequence"]; old=self.collections.get(uri)
            if old is not None and (old["healthy"] or sequence<old["sequence"]):
                raise ContractError("snapshot requires new collection or quarantined stream")
            self.collections[uri]={"sequence":sequence,"members":p["members"],"healthy":True}
            effects.extend(self._update_queries(uri,sequence,resync=True))
            effects.append(("collection",{"sequence":sequence,"outcome":"INITIALIZED" if old is None else "RESYNCED"}))
        elif kind=="CollectionChanged":
            uri=p["collection_uri"]; sequence=p["sequence"]; collection=self.collections.get(uri)
            if collection is None or sequence<=collection["sequence"]:
                raise ContractError("unknown collection or stale sequence")
            before=collection["members"].get(p["member_id"]); after=p["value"]
            contiguous=sequence==collection["sequence"]+1
            members=dict(collection["members"])
            if after is None: members.pop(p["member_id"],None)
            else: members[p["member_id"]]=after
            healthy=collection["healthy"] and contiguous and not (before is None and after is None) and len(members)<=MAX_MEMBERS
            self.collections[uri]={"sequence":sequence,"members":members if healthy else collection["members"],"healthy":healthy}
            effects.extend(self._update_queries(uri,sequence,before=before,after=after))
            effects.append(("collection",{"sequence":sequence,"outcome":"APPLIED" if healthy else "QUARANTINED"}))
        elif kind=="QueryObserved":
            scope=self.opened(p["scope_id"]); oid=p["observation_id"]; uri=p["collection_uri"]
            if scope["decision"] is not None or oid in self.observations: raise ContractError("sealed scope or duplicate observation")
            collection=self.collections.get(uri)
            if collection is None or not collection["healthy"]: raise ContractError("collection unavailable")
            filters=normalized_filter(p["filter"])
            signature=hash_json({"collection_uri":uri,"filter":filters})
            subscribers=self.subscriptions.setdefault(uri,{})
            q=subscribers.get(signature)
            if q is None:
                if len(subscribers)>=MAX_QUERIES: raise ContractError("subscription limit exceeded")
                members=select_members(collection["members"],filters)
                if members is None: raise ContractError("query filter indeterminate")
                q={"uri":"query://"+signature,"signature":signature,"filter":filters,"members":members}
                if q["uri"] in self.resources: raise ContractError("query resource collision")
                subscribers[signature]=q
                record=self.put_resource(self._query_identity(q,collection["sequence"],members),query_managed=True)
                effects.append(("observe",record))
            else:
                if q["members"] is None: raise ContractError("query filter indeterminate")
                record=self.resources[q["uri"]]
            self.observations[oid]={"scope":p["scope_id"],"resource":record,"content":q["members"]}
            scope["reads"].append(oid)
            effects.append(("query_read",{"observation_id":oid,"resource_uri":q["uri"],"query_signature":signature,"members":q["members"]}))
        elif kind=="ResourceObserved":
            scope=self.opened(p["scope_id"]); oid=p["observation_id"]; uri=p["resource_uri"]
            if scope["decision"] is not None or oid in self.observations: raise ContractError("sealed scope or duplicate observation")
            data=identity(p); old=self.resources.get(uri)
            if old is not None and old.get("query_managed"): raise ContractError("managed query requires QueryObserved")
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
            if "content" in p: self.observations[oid]["content"]=p["content"]
            scope["reads"].append(oid)
        elif kind=="DecisionRecorded":
            scope=self.opened(p["scope_id"]); did=p["decision_id"]
            if scope["decision"] is not None or did in self.decisions: raise ContractError("duplicate decision or sealed scope")
            if any(s["parent"]==p["scope_id"] and s["status"]=="open" for s in self.scopes.values()):
                raise ContractError("close nested scopes before recording decision")
            if {d["observation_id"] for d in p["dependencies"]}!=set(scope["reads"]):
                raise ContractError("decision must bind complete scoped read-set")
            bindings={}
            for dep in p["dependencies"]:
                oid=dep["observation_id"]
                obs=self.observations[oid]
                bindings[oid]=obs["resource"]
                if obs["resource"].get("query_managed"):
                    if any(g["type"]!="query_invariant" for g in dep["guards"]): raise ContractError("query requires query invariant")
                    self.query_edges.setdefault(obs["resource"]["identity"]["resource_uri"],set()).add(did)
                elif any(g["type"]=="query_invariant" for g in dep["guards"]):
                    raise ContractError("query invariant requires managed query")
                if dep["guards"]:
                    if not eligible(obs["resource"]) or obs["resource"]["identity"]["resource_uri"].startswith("decision://") or "content" not in obs or not all(evaluate_guard(g,obs["content"]) for g in dep["guards"]):
                        raise ContractError("guard baseline not satisfied or unsupported")
            self.decisions[did]={**p,"revision":None,"bindings":bindings}; scope["decision"]=did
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
            if old is not None and old.get("query_managed"): raise ContractError("managed query requires collection event")
            if old is None or fingerprint(old)!=p["previous_fingerprint"]: raise ContractError("stale or unknown resource correction")
            if old["identity"]==data: raise ContractError("unchanged resource")
            if old["identity"]["trust_tier"]=="native" and data["trust_tier"]=="native" and old["identity"]["version_token"]==data["version_token"]:
                raise ContractError("native version reused for different content")
            new=self.put_resource(data)
            effects.append(("observe",new))
            # Preserve only already-bound edges, never resurrect a failed edge
            # after a later correction. Baselines remain the original ones.
            for did,d in sorted(self.decisions.items()):
                if d["revision"] is None: continue
                prior=bound_deps(d)
                changed=False
                for dep in d["dependencies"]:
                    oid=dep["observation_id"]
                    if not dep["guards"] or d["bindings"][oid]!=old: continue
                    available=eligible(new) and "content" in p
                    individual=[{"index":i,"guard_hash":hash_json(g),"outcome":("PASS" if evaluate_guard(g,p["content"]) else "FAIL") if available else "UNAVAILABLE"} for i,g in enumerate(dep["guards"])]
                    passed=available and all(g["outcome"]=="PASS" for g in individual)
                    record={"kind":"GuardEvaluated","edge_id":hash_json([did,oid]),"decision_id":did,
                        "observation_id":oid,"from_version":old["identity"]["version_token"],"to_version":data["version_token"],
                        "from_hash":old["identity"]["content_hash"],"to_hash":data["content_hash"],
                        "guard_hash":hash_json(dep["guards"]),"outcome":"PRESERVED" if passed else "INVALIDATED"}
                    if p.get("guard_diagnostics_version")=="1.0": record["guard_results"]=individual
                    effects.append(("guard",record))
                    if passed:
                        d["bindings"][oid]=new
                        changed=True
                if changed:
                    effects.append(("rebind",(decision_key(did),prior,bound_deps(d))))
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
                status=Status.VALID if eligible(item) else Status.UNKNOWN
                # Only native local observations are eligible in PR #13; snapshot
                # revalidation and query semantics must be implemented first.
                observed=store._write_observation(c,key,canonical(data),status)
                if observed.version!=item["generation"]: raise ContractError("resource generation mismatch")
            elif kind=="register":
                graph=store._snapshot(c)
                if item.key in graph.groups: raise ContractError("duplicate native decision")
                Graph(graph.facts,{**graph.groups,item.key:item.groups}).order()
                write(c,"CREATE (:Decision {key: $key})",key=item.key)
                store._write_groups(c,item.key,item.groups,revision)
            elif kind=="guard":
                result.setdefault("guard_evaluations",[]).append(item)
            elif kind=="query":
                result.setdefault("query_evaluations",[]).append(item)
            elif kind in ("collection","query_read"):
                result[kind]=item
            elif kind=="rebind":
                key,prior,current=item
                graph=store._snapshot(c)
                if graph.groups.get(key)!=(prior,):
                    raise ContractError("native dependency graph differs from provenance")
                Graph(graph.facts,{**graph.groups,key:(current,)}).order()
                write(c,"MATCH (d:Decision {key: $key})-[r:HAS_JUSTIFICATION]->(j:Justification) CREATE (d)-[:RETIRED_JUSTIFICATION]->(j) DELETE r",key=key)
                store._write_groups(c,key,(current,),revision)
            elif kind=="authorize":
                d=state.decisions.get(item["decision_id"])
                result["outcome"]="BLOCKED"
                if (d is not None and d["revision"] is not None and state.scopes[d["scope_id"]]["status"]=="committed"
                    and item["revision_token"]==expected_revision and canonical(item["action_intent"])==canonical(d["action_intent"])
                    and all(resource==state.resources[resource["identity"]["resource_uri"]] for resource in d["bindings"].values())):
                    graph=store._snapshot(c)
                    if (graph.groups.get(decision_key(item["decision_id"]))==(bound_deps(d),)
                        and graph.statuses().get(decision_key(item["decision_id"]))==Status.VALID):
                        cert=issue(graph,revision,item["action_id"],decision_key(item["decision_id"]),item["action_intent"])
                        result.update(outcome="AUTHORIZED",certificate=asdict(cert))
        if any(kind=="observe" for kind,_ in effects): store._after_observe(c,revision)
        append(c,revision,"provenance",{"event":e,"result":result})
        return result
    return store.worker.run(command)
