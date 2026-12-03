"""Policy-enabled recovery with committed reversible and irreversible transfers."""
import argparse
import json
from .sdk import RetractClient
from .domain import Status
from .recovery import Option
from .policy import PaymentPolicy,PolicyViolation

def run(path):
    with RetractClient(path) as client:
        if client.revision!=0:
            raise ValueError("fresh database required")
        client.configure_payments(PaymentPolicy("USD",{"treasury":100000,"vendor":0,"final_vendor":0},50000,("vendor",)))
        approval=client.observe("approval:vendor",True)
        final_approval=client.observe("approval:final_vendor",True)
        backup=client.observe("review:backup",True)
        client.decide("payment",[[approval]])
        client.decide("final-payment",[[final_approval]])
        def transfer(id,decision,dest,amount):
            payload={"simulated":True,"currency":"USD","source":"treasury","destination":dest,"amount_minor":amount}
            return client.execute(client.authorize(id,decision,payload),payload)
        assert transfer("payment-1","payment","vendor",25000)=="COMMITTED"
        assert transfer("final-1","final-payment","final_vendor",10000)=="COMMITTED"
        before=client.payment_report()
        client.observe("approval:vendor",False,status=Status.INVALID)
        client.observe("approval:final_vendor",False,status=Status.INVALID)
        incident=client.payment_report()
        compensated=client.remediate("payment-1","COMPENSATE")
        try:
            client.remediate("final-1","COMPENSATE")
        except PolicyViolation:
            irreversible_blocked=True
        else:
            raise AssertionError("irreversible compensation unexpectedly accepted")
        escalated=client.remediate("final-1","ESCALATE")
        recovery=client.plan(["payment"],[Option("review","payment",((backup.id,),),5)])
        revision=client.apply(recovery)
        return {"before":before,"incident":incident,"compensation":compensated,"irreversible_blocked":irreversible_blocked,"escalation":escalated,"after":client.payment_report(),"recovery_revision":revision,"proof_digest":client.proof(revision)["digest"],"history":client.verify_history()}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",required=True)
    args=p.parse_args()
    print(json.dumps(run(args.db),indent=2,sort_keys=True))

if __name__=="__main__":
    main()
