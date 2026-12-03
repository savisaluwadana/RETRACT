"""Clean installed-wheel acceptance of the exact incident-first path."""
import argparse
import json
from pathlib import Path
from .studio import Lab
from .domain import canonical
from .proof import verify_native,verify_proof
from .history import replay

def run(directory):
    out=Path(directory)
    out.mkdir(parents=True,exist_ok=False)
    lab=Lab(out)
    try:
        seed=lab.command("seed")
        incident=lab.command("revoke")
        if seed["statuses"]["settlement"]!="VALID" or incident["stale_action"]!="BLOCKED":
            raise ValueError("stale incident gate failed")
        preserved=sorted(k for k,v in incident["statuses"].items() if v=="VALID")
        invalidated=sorted(k for k,v in incident["statuses"].items() if v=="INVALID")
        if preserved!=["daily reporting","liquidity reserve","redundant audit"] or len(invalidated)!=3:
            raise ValueError("unexpected incident blast radius")
        plan=lab.command("plan")["plan"]
        recovered=lab.command("apply")
        if tuple(plan["selected"])!=("backup-review",) or plan["cost"]!=5 or not recovered["verified"] or not verify_proof(lab.proof) or not all(v=="VALID" for v in recovered["statuses"].values()):
            raise ValueError("recovery acceptance failed")
        proof=lab.proof
        path=lab.path
        history=lab.store.history()
        report={"stale_action":incident["stale_action"],"preserved":preserved,"invalidated":invalidated,
                "selected":plan["selected"],"cost":plan["cost"],"proof_digest":proof["digest"],"graph":path.name}
        (out/"proof.json").write_text(canonical(proof)+"\n",encoding="utf-8")
    finally:
        lab.close()
    # Reopen native evidence in a fresh connection after closing the lab.
    if not verify_native(path,proof):
        raise ValueError("persisted proof verification failed")
    report["replayed"]=replay(history,out/"replayed.rl")
    report["verified"]=True
    (out/"report.json").write_text(canonical(report)+"\n",encoding="utf-8")
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",required=True)
    args=p.parse_args()
    print(json.dumps(run(args.out),indent=2,sort_keys=True))
if __name__=="__main__": main()
