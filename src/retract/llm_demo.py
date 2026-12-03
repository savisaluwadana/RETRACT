"""Real optional model chooses between modeled payments; RETRACT retains control."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
from .agent import ActionSpec,AgentGateway,deterministic_agent
from .domain import Status,canonical
from .llm import ModelAgent,ProposalError,ProviderError
from .policy import PaymentPolicy
from .recovery import Option
from .sdk import RetractClient,decision_ref

def run(path,agent,*,proof_path=None):
    with RetractClient(path) as c:
        if c.revision!=0:
            raise ValueError("fresh database required")
        c.configure_payments(PaymentPolicy("USD",{"treasury":100000,"vendor":0},50000,("vendor",)))
        primary=c.observe("risk.primary",True)
        backup=c.observe("risk.backup",True)
        approved=c.observe("approval:vendor",True)
        unknown=c.observe("unsupported",None,status=Status.UNKNOWN)
        c.decide("risk",[[primary]])
        c.decide("settlement",[[decision_ref("risk"),approved]])
        c.decide("unsupported",[[unknown]])
        def transfer(amount):
            return {"simulated":True,"currency":"USD","source":"treasury","destination":"vendor","amount_minor":amount}
        actions=[ActionSpec.simulated("standard","settlement",transfer(10000)),
                 ActionSpec.simulated("expedited","settlement",transfer(20000)),
                 ActionSpec.simulated("unsupported","unsupported",transfer(1))]
        gate=AgentGateway(c,actions)
        original=gate.propose(agent)
        before=c.payment_report()
        c.observe("risk.primary",False,status=Status.INVALID)
        impact=c.impacted(primary)
        blocked=gate.commit(original)
        if blocked!="BLOCKED":
            raise RuntimeError("stale proposal unexpectedly accepted")
        options=[Option("revoked","risk",((primary.id,),),0),Option("backup","risk",((backup.id,),),5),Option("review-plus-approval","risk",((backup.id,approved.id),),12)]
        recovery=c.plan(["risk"],options)
        revision=c.apply(recovery)
        if proof_path is not None:
            c.export_proof(revision,proof_path)
        fresh=gate.propose(agent)
        committed=gate.commit(fresh)
        if committed!="COMMITTED":
            raise RuntimeError("fresh proposal was not committed")
        return {"agent_name":"RETRACT Recovery Agent","provider":getattr(agent,"provider","deterministic"),
                "model":getattr(agent,"model",None),
                "original_selection":original.action_id,"original_revision":original.certificate.revision,
                "stale_action":blocked,"affected":impact,"recovery":asdict(recovery.plan),
                "recovery_revision":revision,"proof_digest":c.proof(revision)["digest"],
                "fresh_selection":fresh.action_id,"fresh_revision":fresh.certificate.revision,
                "fresh_action":committed,"before":before,"after":c.payment_report(),
                "activity":[asdict(a) for a in getattr(agent,"activity",[])],
                "history":c.verify_history()}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True)
    p.add_argument("--proof")
    p.add_argument("--trace",help="new JSON file for selected action and revision trace")
    p.add_argument("--provider",choices=["deterministic","ollama","openai","gemini"],default="deterministic")
    p.add_argument("--model",help="required for live providers")
    p.add_argument("--timeout",type=float,default=60)
    args=p.parse_args()
    from .config import load_local_env
    try:
        load_local_env()
    except ValueError as exc:
        p.error(str(exc))
    if args.provider=="gemini" and not args.model:
        args.model=os.environ.get("RETRACT_GEMINI_MODEL","gemini-3.8-flash")
    if args.provider!="deterministic" and not args.model:
        p.error("--model is required for a live provider")
    if args.trace and Path(args.trace).exists():
        p.error("trace output already exists")
    agent=deterministic_agent if args.provider=="deterministic" else ModelAgent(args.provider,args.model,timeout=args.timeout)
    try:
        result=run(args.db,agent,proof_path=args.proof)
    except (ProposalError,ProviderError) as exc:
        # Do not substitute a deterministic success for a failed live call.
        result={"provider":args.provider,"error":str(exc),"activity":[asdict(a) for a in getattr(agent,"activity",[])]}
        code=1
    else:
        code=0
    if args.trace:
        with Path(args.trace).open("x",encoding="utf-8") as f:
            f.write(canonical(result)+"\n")
    print(json.dumps(result,indent=2,sort_keys=True))
    raise SystemExit(code)

if __name__=="__main__":
    main()
