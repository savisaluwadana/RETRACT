"""Native transaction adapter for the pure provenance state reducer."""
from dataclasses import asdict
from .events import parse_event,ContractError
from .domain import Status,canonical
from .causal import Graph
from .certificates import issue
from .journal import append,checked_history
from .storage import write
from .provenance_state import State,restore,resource_key,decision_key,identity,fingerprint,bound_deps,eligible

def apply_event(store,event,*,expected_revision):
    e=parse_event(event)
    def command(c):
        previous=checked_history(c,expected_revision)
        state=restore(previous)
        # A new event, its graph mutations and the journal are one transaction.
        store._bump(c,expected_revision)
        revision=expected_revision+1
        if e["kind"]=="DecisionOutputReplaced" and store._snapshot(c)!=state.graph():
            raise ContractError("replacement requires matching native provenance graph")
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
            elif kind=="output":
                result.setdefault("output_evaluations",[]).append(item)
            elif kind in ("collection","query_read","replacement","projection"):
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
