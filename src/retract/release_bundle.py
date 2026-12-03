"""Build and verify a portable, synthetic native acceptance bundle."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile
from . import __version__
from .challenge import run as challenge
from .llm_demo import run as agent_demo
from .payment_demo import run as payment_demo
from .agent import deterministic_agent
from .proof import read_proof,verify_native
from .sdk import RetractClient
from .domain import canonical

SCHEMA="retract.bundle.v1"
FILES=("causal.rl","causal-proof.json","causal-report.json",
       "agent.rl","agent-proof.json","agent-report.json",
       "payments.rl","payments-report.json")
MAX_MANIFEST=65536

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def dump(path,data):
    with path.open("x",encoding="utf-8") as f:
        f.write(canonical(data)+"\n")

def read_json(path):
    from .proof import parse_proof
    return parse_proof(path.read_text(encoding="utf-8"))

def build(directory):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=False)
    causal=challenge(directory/"causal.rl",directory/"causal-proof.json")
    agent=agent_demo(directory/"agent.rl",deterministic_agent,proof_path=directory/"agent-proof.json")
    payments=payment_demo(directory/"payments.rl")
    dump(directory/"causal-report.json",causal)
    dump(directory/"agent-report.json",agent)
    dump(directory/"payments-report.json",payments)
    # Relate files are closed by each demo before hashing.
    manifest={"schema":SCHEMA,"version":__version__,"files":{name:{"sha256":sha(directory/name),"bytes":(directory/name).stat().st_size} for name in FILES}}
    dump(directory/"manifest.json",manifest)
    return verify(directory)

def verify(directory,expected_manifest_sha=None):
    """Verify hashes and replay native evidence on copies, never mutate input."""
    directory=Path(directory)
    manifest_path=directory/"manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink() or manifest_path.stat().st_size>MAX_MANIFEST:
        raise ValueError("missing or invalid bundle manifest")
    manifest_hash=sha(manifest_path)
    if expected_manifest_sha is not None and manifest_hash!=expected_manifest_sha:
        raise ValueError("manifest does not match trusted digest")
    manifest=read_json(manifest_path)
    if type(manifest) is not dict or set(manifest)!={"schema","version","files"} or manifest["schema"]!=SCHEMA or manifest["version"]!=__version__ or type(manifest["files"]) is not dict or set(manifest["files"])!=set(FILES):
        raise ValueError("invalid or incompatible manifest")
    for name in FILES:
        path=directory/name
        entry=manifest["files"][name]
        if not path.is_file() or path.is_symlink() or type(entry) is not dict or set(entry)!={"sha256","bytes"} or type(entry["bytes"]) is not int or entry["bytes"]!=path.stat().st_size or entry["sha256"]!=sha(path):
            raise ValueError("artifact integrity failure: "+name)
    if {p.name for p in directory.iterdir()}!=set(FILES)|{"manifest.json"}:
        raise ValueError("unexpected bundle entries")
    heads={}
    with TemporaryDirectory() as temp:
        for name in FILES:
            copyfile(directory/name,Path(temp)/name)
            if sha(Path(temp)/name)!=manifest["files"][name]["sha256"]:
                raise ValueError("artifact changed during verification")
        for prefix in ("causal","agent","payments"):
            path=Path(temp)/(prefix+".rl")
            report=read_json(Path(temp)/(prefix+"-report.json"))
            if prefix!="payments":
                proof=read_proof(Path(temp)/(prefix+"-proof.json"))
                if not verify_native(path,proof) or report["proof_digest"]!=proof["digest"]:
                    raise ValueError("native proof verification failed: "+prefix)
                if report["stale_action"]!="BLOCKED" or report["fresh_action"]!="COMMITTED":
                    raise ValueError("unexpected demo outcome")
            with RetractClient(path) as c:
                checked=c.verify_history()
                events=c.history()
                heads[prefix]=checked["head"]
                if prefix=="causal":
                    if checked["statuses"]!=report["after_repair"] or sum(e["body"]["kind"]=="execute" for e in events)!=1:
                        raise ValueError("causal report does not match native state")
                else:
                    # Canonical JSON normalizes policy destination tuples/lists.
                    if canonical(c.payment_report())!=canonical(report["after"]) or checked!=report["history"]:
                        raise ValueError("payment report does not match native state")
                    if prefix=="payments":
                        obligations={r["status"] for r in report["after"]["obligations"]}
                        if obligations!={"COMPENSATED","MANUAL_REVIEW"}:
                            raise ValueError("unexpected remediation outcomes")
    return {"verified":True,"manifest_sha256":manifest_hash,"version":__version__,"files":len(FILES),"native_replay_heads":heads,"scope":"synthetic modeled execution; integrity, not source authentication"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    create=sub.add_parser("build")
    create.add_argument("--out",required=True)
    check=sub.add_parser("verify")
    check.add_argument("--bundle",required=True)
    check.add_argument("--expected-manifest-sha")
    args=p.parse_args()
    try:
        result=build(args.out) if args.command=="build" else verify(args.bundle,args.expected_manifest_sha)
    except Exception as exc:
        print(json.dumps({"verified":False,"error":str(exc)}))
        raise SystemExit(1)
    print(json.dumps(result,indent=2,sort_keys=True))

if __name__=="__main__":
    main()
