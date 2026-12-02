"""External-agent-style integration using only the public SDK and gateway."""
import argparse
import json
from dataclasses import asdict
from .sdk import RetractClient,decision_ref
from .domain import Status
from .recovery import Option
from .agent import ActionSpec,AgentGateway,deterministic_agent

def run(path,proof_path=None,agent=deterministic_agent):
    with RetractClient(path) as client:
        if client.revision!=0:
            raise ValueError("fresh database required")
        primary=client.observe("primary.approval",True)
        backup=client.observe("backup.approval",True)
        liquidity=client.observe("liquidity",True)
        client.decide("risk",[[primary]])
        client.decide("payment",[[decision_ref("risk"),liquidity]])
        client.decide("audit",[[primary],[backup]])
        gate=AgentGateway(client,[ActionSpec.simulated("payment-1","payment",{"simulated":True,"amount_minor":25000,"currency":"USD"})])
        proposal=gate.propose(agent)
        client.observe("primary.approval",False,status=Status.INVALID)
        affected=client.impacted(primary)
        blocked=gate.commit(proposal)
        options=[Option("revoked","risk",((primary.id,),),0),Option("backup","risk",((backup.id,),),5),Option("enhanced","risk",((backup.id,liquidity.id),),12)]
        previews=client.previews(["risk"],options)
        recovery=client.plan(["risk"],options)
        revision=client.apply(recovery)
        if proof_path:
            client.export_proof(revision,proof_path)
        committed=gate.commit(gate.propose(agent))
        return {"agent":"caller supplied proposal function","affected":affected,"stale_action":blocked,"alternatives":{key:asdict(p) for key,p in previews},"plan":asdict(recovery.plan),"recovery_revision":revision,"proof_digest":client.proof(revision)["digest"],"fresh_action":committed,"final_statuses":client.statuses()}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",required=True)
    parser.add_argument("--proof")
    args=parser.parse_args()
    print(json.dumps(run(args.db,args.proof),indent=2,sort_keys=True))

if __name__=="__main__":
    main()
