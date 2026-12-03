"""Pure transport-independent provenance transitions, without native storage."""
from .events import parse_event,hash_json,ContractError
from .guards import evaluate_guard
from .collections import MAX_MEMBERS,MAX_QUERIES,normalized_filter,matches,select_members
from .domain import Evidence,Decision,Status,canonical
from .causal import Graph,ref

def resource_key(uri):
    return "provenance:resource:"+hash_json(uri)

def decision_key(did):
    return "provenance:decision:"+did

def identity(p):
    data={k:p[k] for k in ("resource_uri","version_token","content_hash","trust_tier","query_signature","revalidation")}
    if p.get("capture_mode")=="projected":
        data.update(capture_mode="projected",projection_paths=p["projection_paths"])
    return data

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
        self.collections={}; self.subscriptions={}; self.query_edges={}; self.versions={}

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
        self.versions[(uri,generation)]=record
        return record

    def graph(self):
        facts={Evidence(resource_key(uri),generation,"",Status.VALID).id:
               (Status.VALID if eligible(r) else Status.UNKNOWN) if self.resources[uri]==r else Status.INVALID
               for (uri,generation),r in self.versions.items()}
        groups={decision_key(did):(bound_deps(d),) for did,d in self.decisions.items() if d["revision"] is not None}
        return Graph(facts,groups)

    def _replace_output(self,p,revision):
        did=p["decision_id"]; replacement=p["replacement_id"]
        old=self.decisions.get(did); fresh=self.decisions.get(replacement)
        if (old is None or fresh is None or did==replacement or old["revision"]!=p["previous_output_revision"]
            or fresh["revision"] is None or fresh["revision"]<=old["revision"] or fresh["output_hash"]!=p["output_hash"]):
            raise ContractError("stale or invalid replacement")
        graph=self.graph()
        if graph.statuses().get(decision_key(replacement))!=Status.VALID:
            raise ContractError("replacement decision not valid")
        prior=bound_deps(old)
        old_output=self.resources["decision://"+did]
        # Copy the freshly captured scoped justification; not a model-supplied status.
        self.decisions[did]={**fresh,"decision_id":did,"revision":revision,"bindings":dict(fresh["bindings"])}
        for dep in fresh["dependencies"]:
            r=fresh["bindings"][dep["observation_id"]]
            if r.get("query_managed"): self.query_edges.setdefault(r["identity"]["resource_uri"],set()).add(did)
        current=self.decisions[did]
        # Check cycles and validity before allowing any parent edge to advance.
        prospective=self.graph()
        prospective.order()
        if prospective.statuses().get(decision_key(did))!=Status.VALID:
            raise ContractError("replacement does not justify child")
        output={**old_output["identity"],"version_token":str(revision),"content_hash":p["output_hash"]}
        new=self.put_resource(output)
        effects=[("rebind",(decision_key(did),prior,bound_deps(current))),("observe",new)]
        # Native decision edges enforce transitive validity at all levels.
        # Only direct output consumers need a version rebind; output of each
        # intermediate parent is unchanged, so its own parents depend on validity.
        for key in prospective.order():
            parent=key[len("provenance:decision:"):]
            if parent==did: continue
            d=self.decisions[parent]; prior=bound_deps(d); changed=False
            for dep in d["dependencies"]:
                oid=dep["observation_id"]
                if d["bindings"][oid]!=old_output: continue
                same=old_output["identity"]["content_hash"]==new["identity"]["content_hash"]
                guards=dep["guards"]
                outcomes=[{"index":i,"guard_hash":hash_json(g),"outcome":("PASS" if evaluate_guard(g,p["content"]) else "FAIL") if "content" in p else "UNAVAILABLE"} for i,g in enumerate(guards)]
                passed=same or bool(guards and all(x["outcome"]=="PASS" for x in outcomes))
                effects.append(("output",{"kind":"DecisionOutputEvaluated","decision_id":parent,"child_id":did,
                    "edge_id":hash_json([parent,oid]),"from_hash":old_output["identity"]["content_hash"],"to_hash":new["identity"]["content_hash"],
                    "child_valid":True,"guard_results":outcomes,"outcome":"PRESERVED" if passed else "INVALIDATED"}))
                if passed:
                    d["bindings"][oid]=new; changed=True
            if changed: effects.append(("rebind",(key,prior,bound_deps(d))))
        effects.append(("replacement",{"decision_id":did,"replacement_id":replacement,"output_revision":revision,"output_hash":p["output_hash"]}))
        return effects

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
                ident=obs["resource"]["identity"]
                if ident.get("capture_mode")=="projected" and any(g.get("path") not in ident["projection_paths"] for g in dep["guards"]):
                    raise ContractError("guard path not covered by projection")
                if dep["guards"]:
                    if not eligible(obs["resource"]) or "content" not in obs or not all(evaluate_guard(g,obs["content"]) for g in dep["guards"]):
                        raise ContractError("guard baseline not satisfied or unsupported")
            self.decisions[did]={**p,"revision":None,"bindings":bindings}; scope["decision"]=did
            projected=[{"observation_id":dep["observation_id"],"projection_paths":bindings[dep["observation_id"]]["identity"]["projection_paths"],"guarded":bool(dep["guards"])}
                for dep in p["dependencies"] if bindings[dep["observation_id"]]["identity"].get("capture_mode")=="projected"]
            if projected: effects.append(("projection",projected))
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
                    available=eligible(new) and "content" in p and old["identity"].get("projection_paths")==data.get("projection_paths")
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
        elif kind=="DecisionOutputReplaced":
            effects.extend(self._replace_output(p,revision))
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

