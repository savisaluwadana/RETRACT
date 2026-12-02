"""Runnable, deterministic financial sandbox using actual Relate graph edges."""
import argparse
import json
from dataclasses import asdict
from .causal_store import CausalStore
from .causal import ref
from .domain import Decision, Status
from .recovery import Option, verify
from .proof import write_proof

def run(path, proof_path=None):
    with CausalStore(path) as store:
        if store.revision() != 0:
            raise ValueError("use a fresh database")
        primary = store.observe("counterparty.primary",True,expected_revision=0)
        backup = store.observe("counterparty.backup",True,expected_revision=1)
        independent = store.observe("reporting.approval",True,expected_revision=2)
        store.register(Decision("risk",((primary.id,),)),expected_revision=3)
        store.register(Decision("settlement",((ref("risk"),),)),expected_revision=4)
        store.register(Decision("redundant",((primary.id,),(backup.id,))),expected_revision=5)
        store.register(Decision("reporting",((independent.id,),)),expected_revision=6)
        before = store.snapshot().statuses()
        payload = {"simulated":True,"amount_minor":10000}
        pending = store.certificate("payment-001","settlement",payload)
        store.observe("counterparty.primary",False,Status.INVALID,expected_revision=7)
        invalidated = store.snapshot().statuses()
        affected = store.impacted(primary.id)
        blocked = store.execute(pending,payload)
        options = [Option("backup","risk",((backup.id,),),5),Option("invalid-primary","risk",((primary.id,),),0)]
        revision, plan = store.plan(["risk"],options)
        verified = verify(store.snapshot(),plan,options)
        if not verified:
            raise RuntimeError("recovery verification failed")
        recovery_revision = store.apply(plan,options,expected_revision=revision)
        proof = store.recovery_proof(recovery_revision)
        if proof_path is not None:
            write_proof(proof_path, proof)
        fresh = store.certificate("payment-001","settlement",payload)
        committed = store.execute(fresh,payload)
        return {"before":before,"after_revocation":invalidated,"affected":affected,"stale_action":blocked,"plan":asdict(plan),"verified":verified,"after_repair":store.snapshot().statuses(),"fresh_action":committed,"recovery_revision":recovery_revision,"proof_digest":proof["digest"]}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db",required=True)
    p.add_argument("--proof", help="write proof JSON to a new file")
    args = p.parse_args()
    print(json.dumps(run(args.db,args.proof),indent=2,sort_keys=True))

if __name__ == "__main__":
    main()
