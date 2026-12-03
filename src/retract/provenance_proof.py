"""Storage-free provenance witness verification. No Relate or storage imports.

This is semantic verification of the supplied complete provenance-only journal,
not physical database attestation or external source authentication.
"""
import argparse
import json
from dataclasses import asdict
from pathlib import Path
from .events import canonical_bytes,hash_json,parse_event,ContractError,_unique
from .domain import digest,canonical,Status
from .causal import reference_statuses
from .certificates import Certificate,issue,validate
from .provenance_state import State,decision_key,bound_deps

SCHEMA="retract.provenance-proof.v2"
MAX_BYTES=16*1024*1024
MAX_EVENTS=4096

def evaluate(history):
    if type(history) is not list or len(history)>MAX_EVENTS:
        raise ContractError("bounded witness required")
    state=State()
    previous="0"*64
    committed=set()
    issued={}
    for revision,entry in enumerate(history,1):
        if type(entry) is not dict or set(entry)!={"body","hash"}:
            raise ContractError("invalid witness envelope")
        b=entry["body"]
        if type(b) is not dict or set(b)!={"revision","kind","payload","previous","state_digest"} or type(b["revision"]) is not int or b["revision"]!=revision or b["previous"]!=previous or digest(b)!=entry["hash"]:
            raise ContractError("invalid witness chain")
        if type(b["state_digest"]) is not str or len(b["state_digest"])!=64 or any(x not in "0123456789abcdef" for x in b["state_digest"]):
            raise ContractError("invalid native state commitment")
        payload=b["payload"]
        if b["kind"]=="provenance":
            if type(payload) is not dict or set(payload)!={"event","result"}: raise ContractError("invalid provenance witness")
            e=parse_event(payload["event"])
            effects=state.transition(e,revision)
            result={"event_id":e["event_id"],"revision":revision}
            graph=state.graph()
            graph.order()
            for kind,item in effects:
                if kind=="guard": result.setdefault("guard_evaluations",[]).append(item)
                elif kind=="query": result.setdefault("query_evaluations",[]).append(item)
                elif kind=="output": result.setdefault("output_evaluations",[]).append(item)
                elif kind in ("collection","query_read","replacement","projection"): result[kind]=item
                elif kind=="authorize":
                    d=state.decisions.get(item["decision_id"])
                    result["outcome"]="BLOCKED"
                    if (d is not None and d["revision"] is not None and state.scopes[d["scope_id"]]["status"]=="committed"
                        and item["revision_token"]==revision-1 and canonical(item["action_intent"])==canonical(d["action_intent"])
                        and all(r==state.resources[r["identity"]["resource_uri"]] for r in d["bindings"].values())
                        and graph.groups.get(decision_key(item["decision_id"]))==(bound_deps(d),)
                        and reference_statuses(graph).get(decision_key(item["decision_id"]))==Status.VALID):
                        cert=issue(graph,revision,item["action_id"],decision_key(item["decision_id"]),item["action_intent"])
                        result.update(outcome="AUTHORIZED",certificate=asdict(cert))
                        issued[cert.checksum]=cert
                elif kind not in ("observe","register","rebind"): raise ContractError("unknown semantic effect")
            if result!=payload["result"]: raise ContractError("witness verdict differs at revision "+str(revision))
        elif b["kind"]=="execute":
            if type(payload) is not dict or set(payload)!={"certificate","payload"}: raise ContractError("invalid execution witness")
            cert=Certificate(**payload["certificate"])
            if issued.get(cert.checksum)!=cert or cert.action_id in committed or not validate(state.graph(),revision-1,cert,payload["payload"]):
                raise ContractError("invalid simulated execution witness")
            committed.add(cert.action_id)
        else:
            raise ContractError("mixed legacy/payment/recovery histories not supported by provenance proof v2")
        previous=entry["hash"]
    return {"revision":len(history),"journal_head":previous,
            "decision_statuses":{k:v.value for k,v in reference_statuses(state.graph()).items()},
            "collections":{k:{"sequence":v["sequence"],"status":"HEALTHY" if v["healthy"] else "QUARANTINED"} for k,v in sorted(state.collections.items())},
            "simulated_actions":sorted(committed)}

def build(history):
    history=json.loads(canonical_bytes(history))
    body={"proof_version":SCHEMA,"canonical_profile":"RETRACT-JSON-v1","hash_alg":"SHA-256",
          "witness":history,"verdict":evaluate(history)}
    proof={"body":body,"digest":hash_json(body)}
    if len(canonical_bytes(proof))>MAX_BYTES: raise ContractError("proof exceeds size limit")
    return proof

def verify(proof,*,expected_digest=None,expected_head=None):
    """Fail closed on invalid input; an external pinned digest/head is optional."""
    try:
        if type(proof) is not dict or set(proof)!={"body","digest"} or len(canonical_bytes(proof))>MAX_BYTES: return False
        body=proof["body"]
        if type(body) is not dict or set(body)!={"proof_version","canonical_profile","hash_alg","witness","verdict"}: return False
        if (body["proof_version"],body["canonical_profile"],body["hash_alg"])!=(SCHEMA,"RETRACT-JSON-v1","SHA-256"): return False
        if hash_json(body)!=proof["digest"] or (expected_digest is not None and expected_digest!=proof["digest"]): return False
        computed=evaluate(body["witness"])
        return computed==body["verdict"] and (expected_head is None or computed["journal_head"]==expected_head)
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RecursionError):
        return False

def read(path):
    with Path(path).open("rb") as f: data=f.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES: raise ContractError("proof exceeds size limit")
    return json.loads(data,object_pairs_hook=_unique)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proof")
    parser.add_argument("--expected-digest")
    parser.add_argument("--expected-head")
    args=parser.parse_args()
    try:
        proof=read(args.proof)
        ok=verify(proof,expected_digest=args.expected_digest,expected_head=args.expected_head)
    except (OSError,ValueError,UnicodeError,RecursionError):
        ok=False
    print(json.dumps({"verified":ok,"scope":"supplied provenance witness; not native physical state or external authenticity"}))
    raise SystemExit(0 if ok else 1)

if __name__=="__main__":
    main()
