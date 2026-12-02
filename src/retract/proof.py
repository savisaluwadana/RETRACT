"""Portable recovery evidence and independent offline verification.

A proof establishes consistency relative to an explicit snapshot and finite
catalog. It is not a signature, source attestation or proof of real-world safety.
"""
import argparse
import hmac
import json
from dataclasses import asdict
from pathlib import Path
from .causal import Graph, reference_statuses
from .domain import Status, canonical, digest
from .recovery import Option, Plan, verify, apply_options

SCHEMA = "retract.recovery.v1"
MAX_BYTES = 16 * 1024 * 1024
MAX_COMBINATIONS = 10000

def _groups(groups):
    if not isinstance(groups, (tuple,list)) or not groups:
        raise ValueError("invalid justification groups")
    result = []
    for group in groups:
        if not isinstance(group, (tuple,list)) or not group or any(type(i) is not str or not i for i in group):
            raise ValueError("invalid evidence reference")
        if len(set(group)) != len(group):
            raise ValueError("duplicate evidence reference")
        result.append(tuple(group))
    return tuple(result)

def graph_data(graph):
    return {"facts": {k: str(v) for k,v in graph.facts.items()}, "groups": {k:[list(g) for g in groups] for k,groups in graph.groups.items()}}

def _graph(data):
    if type(data) is not dict or set(data) != {"facts","groups"}:
        raise ValueError("invalid graph")
    for key in ("facts","groups"):
        if type(data[key]) is not dict or any(type(k) is not str or not k for k in data[key]):
            raise ValueError("invalid graph entries")
    graph = Graph({k:Status(v) for k,v in data["facts"].items()},{k:_groups(v) for k,v in data["groups"].items()})
    graph.order()
    return graph

def _equivalent(graph):
    # Group and input order have no logical significance.
    return Graph(dict(graph.facts),{k:tuple(sorted(tuple(sorted(g)) for g in groups)) for k,groups in graph.groups.items()})

def _options(data):
    if type(data) is not list:
        raise ValueError("invalid catalog")
    result=[]
    for item in data:
        if type(item) is not dict or set(item) != {"id","decision","groups","cost"}:
            raise ValueError("invalid option")
        if any(type(item[k]) is not str or not item[k] for k in ("id","decision")) or type(item["cost"]) is not int or item["cost"] < 0:
            raise ValueError("invalid option fields")
        result.append(Option(item["id"],item["decision"],_groups(item["groups"]),item["cost"]))
    return result

def _plan(data):
    if type(data) is not dict or set(data) != {"graph_digest","catalog_digest","targets","selected","cost","status","explored"}:
        raise ValueError("invalid plan")
    for key in ("targets","selected"):
        if type(data[key]) is not list or any(type(i) is not str or not i for i in data[key]):
            raise ValueError("invalid plan identifiers")
    if type(data["cost"]) is not int or data["cost"] < 0 or type(data["explored"]) is not int or data["explored"] < 1:
        raise ValueError("invalid plan metrics")
    if data["status"] not in ("OPTIMAL","FEASIBLE"):
        raise ValueError("non-executable plan")
    return Plan(data["graph_digest"],data["catalog_digest"],tuple(data["targets"]),tuple(data["selected"]),data["cost"],data["status"],data["explored"])

def create_proof(before, after, plan, options, revision):
    body = {"schema":SCHEMA,"base_revision":revision,"recovery_revision":revision+1,
            "before":graph_data(before),"after":graph_data(after),
            "plan":asdict(plan),"catalog":[asdict(o) for o in options],
            "before_status":reference_statuses(before),"after_status":reference_statuses(after)}
    body = json.loads(canonical(body))
    envelope = {"body":body,"digest":digest(body)}
    if not verify_proof(envelope):
        raise ValueError("inconsistent recovery evidence")
    return envelope

def verify_proof(envelope, expected_digest=None):
    """Fail closed, including when independent enumeration cannot finish."""
    try:
        if type(envelope) is not dict or set(envelope) != {"body","digest"}:
            return False
        body, checksum = envelope["body"], envelope["digest"]
        if type(checksum) is not str or not hmac.compare_digest(checksum,digest(body)):
            return False
        if expected_digest is not None and not hmac.compare_digest(checksum,expected_digest):
            return False
        if type(body) is not dict or set(body) != {"schema","base_revision","recovery_revision","before","after","plan","catalog","before_status","after_status"} or body["schema"] != SCHEMA:
            return False
        revision = body["base_revision"]
        if type(revision) is not int or revision < 0 or type(body["recovery_revision"]) is not int or body["recovery_revision"] != revision+1:
            return False
        before, after = _graph(body["before"]), _graph(body["after"])
        plan, options = _plan(body["plan"]), _options(body["catalog"])
        if tuple(sorted(set(plan.targets))) != plan.targets or len(set(plan.selected)) != len(plan.selected):
            return False
        if not verify(before,plan,options,max_combinations=MAX_COMBINATIONS):
            return False
        by_id = {o.id:o for o in options}
        reconstructed = apply_options(before,[by_id[i] for i in plan.selected])
        if _equivalent(reconstructed) != _equivalent(after):
            return False
        if reference_statuses(before) != body["before_status"] or reference_statuses(after) != body["after_status"]:
            return False
        return True
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,OverflowError):
        return False

def _unique(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key]=value
    return result

def parse_proof(raw):
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise ValueError("proof too large")
    def reject(value):
        raise ValueError("non-finite JSON value")
    return json.loads(raw,object_pairs_hook=_unique,parse_constant=reject)

def read_proof(path):
    with Path(path).open("rb") as handle:
        raw=handle.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("proof too large")
    return parse_proof(raw.decode("utf-8"))

def write_proof(path, proof):
    if not verify_proof(proof):
        raise ValueError("cannot export invalid proof")
    raw=canonical(proof)
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise ValueError("proof too large")
    # Never silently overwrite previous audit evidence.
    with Path(path).open("x",encoding="utf-8") as handle:
        handle.write(raw+"\n")

def verify_native(path, proof):
    """Match proof to a committed record in an existing read-only Relate file."""
    import relate
    if not Path(path).is_file() or not verify_proof(proof):
        return False
    conn=relate.connect(str(path),read_only=True)
    try:
        records=conn.execute("MATCH (r:RecoveryRecord {revision: $revision}) RETURN r.proof_json AS proof, r.proof_digest AS digest",{"revision":proof["body"]["recovery_revision"]}).fetchall()
        return len(records)==1 and records[0]["digest"]==proof["digest"] and parse_proof(records[0]["proof"])==proof
    finally:
        conn.close()

def main():
    p=argparse.ArgumentParser(description="Verify portable RETRACT recovery evidence")
    p.add_argument("proof")
    p.add_argument("--expected-digest",help="trusted separately recorded SHA-256 digest")
    p.add_argument("--db",help="optional original native Relate file (read only)")
    args=p.parse_args()
    try:
        proof=read_proof(args.proof)
        ok=verify_proof(proof,args.expected_digest)
        if ok and args.db:
            ok=verify_native(args.db,proof)
        print(json.dumps({"verified":ok,"digest":proof.get("digest") if isinstance(proof,dict) else None,"native_record_checked":bool(ok and args.db),"scope":"declared model and catalog; no external authenticity guarantee"}))
    except Exception as exc:
        print(json.dumps({"verified":False,"error":str(exc)}))
        ok=False
    raise SystemExit(0 if ok else 1)

if __name__=="__main__":
    main()
