"""Versioned transport-neutral provenance contract; no adapter or native imports."""
import json
import re
from hashlib import sha256

SCHEMA="retract.provenance.v1"
FIELDS={
 "ScopeOpened":{"scope_id","parent_scope_id"},
 "ResourceObserved":{"observation_id","scope_id","resource_uri","version_token","content_hash","trust_tier","query_signature","revalidation"},
 "DecisionRecorded":{"decision_id","scope_id","action_intent","dependencies","output_hash"},
 "ScopeClosed":{"scope_id","status"},
 "ResourceChanged":{"resource_uri","previous_fingerprint","version_token","content_hash","trust_tier","query_signature","revalidation"},
 "AuthorizationRequested":{"decision_id","revision_token","action_id","action_intent"},
 "CollectionSnapshot":{"collection_uri","sequence","members"},
 "CollectionChanged":{"collection_uri","sequence","member_id","value"},
 "QueryObserved":{"scope_id","observation_id","collection_uri","filter"},
 "DecisionOutputReplaced":{"decision_id","replacement_id","previous_output_revision","output_hash"},
}
class ContractError(ValueError):
    pass

def _json_value(value,depth=0):
    if depth>64: raise ContractError("JSON nesting exceeds limit")
    if value is None or type(value) is bool: return
    if type(value) is int and abs(value)<=9007199254740991: return
    if type(value) is str:
        if any(0xd800<=ord(c)<=0xdfff for c in value): raise ContractError("unpaired surrogate")
        return
    if type(value) is list:
        for item in value: _json_value(item,depth+1)
        return
    if type(value) is dict:
        for k,v in value.items():
            if type(k) is not str: raise ContractError("JSON keys must be strings")
            _json_value(k,depth+1); _json_value(v,depth+1)
        return
    raise ContractError("unsupported JSON value; use decimal strings for nonintegers")

def canonical_bytes(value):
    _json_value(value)
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("utf-8")

def hash_json(value):
    return sha256(canonical_bytes(value)).hexdigest()

def _unique(pairs):
    result={}
    for k,v in pairs:
        if k in result: raise ContractError("duplicate JSON key")
        result[k]=v
    return result

def _identifier(value):
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}",value):
        raise ContractError("invalid identifier")
    return value

def _hash(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}",value):
        raise ContractError("invalid SHA-256 digest")

def _resource(p):
    uri=p["resource_uri"]
    if type(uri) is not str or not 1<=len(uri)<=1024 or "://" not in uri or any(ord(c)<33 or ord(c)==127 for c in uri):
        raise ContractError("resource URI required")
    tier=p["trust_tier"]
    if tier not in ("native","snapshot","unverifiable"): raise ContractError("invalid trust tier")
    token=p["version_token"]
    content=p["content_hash"]
    if token is not None and (type(token) is not str or not 1<=len(token)<=512):
        raise ContractError("invalid version token")
    if content is not None: _hash(content)
    if p["query_signature"] is not None: _hash(p["query_signature"])
    recipe=p["revalidation"]
    if recipe is not None:
        if type(recipe) is not dict or set(recipe)!={"tool_name","canonical_args","idempotent_read_only"} or recipe["idempotent_read_only"] is not True or type(recipe["canonical_args"]) is not dict:
            raise ContractError("trusted read-only recipe required")
        _identifier(recipe["tool_name"])
    if tier=="native" and (token is None or content is None):
        raise ContractError("native token and content hash required")
    if tier=="snapshot" and (content is None or token!=content or recipe is None):
        raise ContractError("snapshot hash token and read-only recipe required")
    if tier=="unverifiable" and token is not None:
        raise ContractError("unverifiable observation cannot assert a version")

def parse_event(value):
    """Strict schema and normalized copy; duplicate keys rejected at wire boundary."""
    if isinstance(value,(str,bytes)):
        if len(value)>262144: raise ContractError("event exceeds size limit")
        try: value=json.loads(value,object_pairs_hook=_unique)
        except (ValueError,UnicodeError,RecursionError) as exc: raise ContractError("invalid event JSON") from exc
    encoded=canonical_bytes(value)
    if len(encoded)>262144: raise ContractError("event exceeds size limit")
    e=json.loads(encoded)
    if type(e) is not dict or set(e)!={"schema_version","event_id","kind","payload"} or e["schema_version"]!=SCHEMA:
        raise ContractError("invalid event envelope")
    _identifier(e["event_id"])
    kind=e["kind"]; p=e["payload"]
    if type(kind) is not str or kind not in FIELDS or type(p) is not dict:
        raise ContractError("invalid event payload")
    allowed=FIELDS[kind]
    if kind in ("ResourceObserved","ResourceChanged") and "content" in p:
        allowed=allowed|{"content"}
    if kind in ("ResourceObserved","ResourceChanged") and "capture_mode" in p:
        allowed=allowed|{"capture_mode"}
        if p["capture_mode"]=="projected": allowed=allowed|{"projection_paths"}
        elif p["capture_mode"]!="full": raise ContractError("invalid capture mode")
        if "content" not in p: raise ContractError("capture requires content")
    if kind=="DecisionOutputReplaced" and "content" in p: allowed=allowed|{"content"}
    if kind=="ResourceChanged" and "guard_diagnostics_version" in p:
        if p["guard_diagnostics_version"]!="1.0": raise ContractError("invalid diagnostics version")
        allowed=allowed|{"guard_diagnostics_version"}
    if set(p)!=allowed:
        raise ContractError("invalid event payload")
    for key in ("scope_id","decision_id","observation_id","action_id"):
        if key in p: _identifier(p[key])
    if kind=="ScopeOpened" and p["parent_scope_id"] is not None: _identifier(p["parent_scope_id"])
    if kind in ("ResourceObserved","ResourceChanged"):
        _resource(p)
        if "content" in p:
            if p.get("capture_mode")=="projected":
                from .projections import normalize_paths,project,projected_hash
                paths=normalize_paths(p["projection_paths"])
                if paths!=p["projection_paths"] or type(p["content"]) is not dict or project(p["content"],paths)!=p["content"]:
                    raise ContractError("invalid projected content")
                digest=projected_hash(p["content"],paths)
            else: digest=hash_json(p["content"])
            if digest!=p["content_hash"]: raise ContractError("content hash mismatch")
    if kind=="DecisionOutputReplaced":
        _identifier(p["replacement_id"]); _hash(p["output_hash"])
        if type(p["previous_output_revision"]) is not int or p["previous_output_revision"]<1:
            raise ContractError("invalid previous output revision")
        if "content" in p and hash_json(p["content"])!=p["output_hash"]: raise ContractError("output hash mismatch")
    if kind=="ResourceChanged": _hash(p["previous_fingerprint"])
    if kind=="ScopeClosed" and p["status"] not in ("committed","aborted"): raise ContractError("invalid scope status")
    if kind=="DecisionRecorded":
        _hash(p["output_hash"])
        if type(p["action_intent"]) is not dict or type(p["dependencies"]) is not list or not p["dependencies"]:
            raise ContractError("decision requires intent and dependencies")
        seen=set()
        for d in p["dependencies"]:
            if type(d) is not dict or set(d)!={"observation_id","guards"}: raise ContractError("invalid dependency")
            oid=_identifier(d["observation_id"])
            if oid in seen: raise ContractError("duplicate dependency")
            seen.add(oid)
            if type(d["guards"]) is not list or len(d["guards"])>16: raise ContractError("invalid guards")
            from .guards import validate_guard
            for g in d["guards"]:
                try: validate_guard(g)
                except ValueError as exc: raise ContractError("invalid declarative guard") from exc
    if kind in ("CollectionSnapshot","CollectionChanged","QueryObserved"):
        from .collections import collection_uri,validate_members,normalized_filter
        try:
            collection_uri(p["collection_uri"])
            if kind in ("CollectionSnapshot","CollectionChanged"):
                if type(p["sequence"]) is not int or p["sequence"]<0: raise ValueError("invalid collection sequence")
                if kind=="CollectionSnapshot": validate_members(p["members"])
                else:
                    _identifier(p["member_id"])
                    if p["value"] is not None and type(p["value"]) is not dict: raise ValueError("member object or null required")
            else: normalized_filter(p["filter"])
        except ValueError as exc: raise ContractError("invalid collection event: "+str(exc)) from exc
    if kind=="AuthorizationRequested":
        if type(p["revision_token"]) is not int or p["revision_token"]<0 or type(p["action_intent"]) is not dict:
            raise ContractError("invalid authorization request")
    return e

def event(kind,event_id,**payload):
    return parse_event({"schema_version":SCHEMA,"event_id":event_id,"kind":kind,"payload":payload})
