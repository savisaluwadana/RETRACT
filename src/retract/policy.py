"""Explicit single-currency simulated financial policy, not external banking."""
from dataclasses import dataclass,asdict
import json
from .domain import canonical,digest,Status
from .storage import rows,write

MAX_MINOR=10**12

class PolicyViolation(ValueError):
    pass

@dataclass(frozen=True)
class PaymentPolicy:
    currency: str
    opening: dict[str,int]
    transfer_limit: int
    reversible_destinations: tuple[str,...]

    def __post_init__(self):
        if type(self.currency) is not str or len(self.currency)!=3 or not self.currency.isascii() or not self.currency.isalpha() or self.currency!=self.currency.upper():
            raise PolicyViolation("invalid currency")
        if type(self.opening) is not dict or len(self.opening)<2 or any(type(k) is not str or not k or type(v) is not int or not 0<=v<=MAX_MINOR for k,v in self.opening.items()):
            raise PolicyViolation("invalid opening balances")
        if sum(self.opening.values())>MAX_MINOR or type(self.transfer_limit) is not int or not 0<self.transfer_limit<=MAX_MINOR:
            raise PolicyViolation("invalid transfer limit or total balance")
        if not isinstance(self.reversible_destinations,(tuple,list)) or any(type(k) is not str or k not in self.opening for k in self.reversible_destinations) or len(set(self.reversible_destinations))!=len(self.reversible_destinations):
            raise PolicyViolation("invalid reversible destinations")

def load(c):
    found=rows(c,"MATCH (p:PaymentPolicy) RETURN p.config_json AS config")
    if not found:
        return None
    if len(found)!=1:
        raise PolicyViolation("ambiguous payment policy")
    return PaymentPolicy(**json.loads(found[0]["config"]))

def postings(c):
    return [dict(r) for r in rows(c,"MATCH (p:LedgerPosting) RETURN p.id AS id, p.account AS account, p.delta AS delta, p.action_id AS action_id, p.kind AS kind")]

def balances(policy,entries):
    result=dict(policy.opening)
    groups={}
    seen=set()
    for p in entries:
        if p["id"] in seen or p["account"] not in result or type(p["delta"]) is not int or p["delta"]==0 or p["kind"] not in ("TRANSFER","COMPENSATION"):
            raise PolicyViolation("invalid ledger posting")
        seen.add(p["id"])
        result[p["account"]]+=p["delta"]
        groups.setdefault((p["action_id"],p["kind"]),[]).append(p)
    for pair in groups.values():
        if len(pair)!=2 or pair[0]["account"]==pair[1]["account"] or sum(p["delta"] for p in pair)!=0:
            raise PolicyViolation("unbalanced posting pair")
    if any(v<0 for v in result.values()) or sum(result.values())!=sum(policy.opening.values()):
        raise PolicyViolation("ledger conservation or liquidity violation")
    return result

def transfer_fields(policy,payload):
    if type(payload) is not dict or set(payload)!={"simulated","currency","source","destination","amount_minor"} or payload["simulated"] is not True:
        raise PolicyViolation("policy requires an exact simulated transfer payload")
    src,dst,amount=payload["source"],payload["destination"],payload["amount_minor"]
    if type(src) is not str or type(dst) is not str or src not in policy.opening or dst not in policy.opening or src==dst:
        raise PolicyViolation("invalid transfer accounts")
    if payload["currency"]!=policy.currency or type(amount) is not int or not 0<amount<=policy.transfer_limit:
        raise PolicyViolation("currency, amount or transfer limit violation")
    return src,dst,amount

def approved(c,destination):
    found=rows(c,"MATCH (f:Fact {key: $key})-[:CURRENT]->(v:FactVersion) RETURN v.status AS status, v.value_json AS value",key="approval:"+destination)
    return len(found)==1 and found[0]["status"]==Status.VALID and json.loads(found[0]["value"]) is True

def obligations(c):
    return sorted((dict(r) for r in rows(c,"MATCH (r:Remediation) RETURN r.action_id AS action_id, r.status AS status, r.reason AS reason, r.detected_revision AS detected_revision, r.resolved_revision AS resolved_revision")),key=lambda r:r["action_id"])

def check_execution(c,policy,payload):
    src,dst,amount=transfer_fields(policy,payload)
    if any(r["status"]!="COMPENSATED" for r in obligations(c)):
        raise PolicyViolation("unresolved remediation freezes new transfers")
    if not approved(c,dst):
        raise PolicyViolation("counterparty approval absent or revoked")
    if balances(policy,postings(c))[src]<amount:
        raise PolicyViolation("insufficient liquidity")

def pair(c,policy,action_id,kind,src,dst,amount):
    for account,delta in ((src,-amount),(dst,amount)):
        write(c,"CREATE (:LedgerPosting {id: $id, account: $account, delta: $delta, action_id: $action, kind: $kind})",
              id=digest([action_id,kind,account]),account=account,delta=delta,action=action_id,kind=kind)
    balances(policy,postings(c))

def actions(c):
    return [dict(r) for r in rows(c,"MATCH (a:SimulatedAction)-[:AUTHORIZED_BY]->(d:Decision) RETURN a.id AS id, a.payload_json AS payload, d.key AS decision")]

def detect(c,policy,graph,revision):
    """Latch obligations on evidence correction; later graph repair cannot erase them."""
    existing={r["action_id"] for r in obligations(c)}
    statuses=graph.statuses()
    for action in actions(c):
        if action["id"] in existing:
            continue
        _,dst,_=transfer_fields(policy,json.loads(action["payload"]))
        reasons=[]
        if statuses.get(action["decision"])!=Status.VALID:
            reasons.append("decision invalid or unknown")
        if not approved(c,dst):
            reasons.append("counterparty approval invalid")
        if reasons:
            write(c,"CREATE (:Remediation {action_id: $id, status: 'OPEN', reason: $reason, detected_revision: $revision})",
                  id=action["id"],reason="; ".join(reasons),revision=revision)

def require_recovery_ready(c):
    if any(r["status"]=="OPEN" for r in obligations(c)):
        raise PolicyViolation("resolve or escalate open remediation before graph recovery")

def report(c):
    policy=load(c)
    if policy is None:
        return None
    entries=postings(c)
    return {"policy":asdict(policy),"balances":balances(policy,entries),"postings":sorted(entries,key=lambda p:p["id"]),"obligations":obligations(c)}
